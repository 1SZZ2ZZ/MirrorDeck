package com.yingchuang.cast

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import android.util.Size
import android.view.Surface
import android.view.WindowManager
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import kotlin.math.abs

/**
 * 手机相机推流：Camera2 直接输出到 MediaCodec 的输入 Surface，
 * 编码成 H.264 后走后台待命那条连接（T_VIDEO）发给电脑。
 *
 * 不经过 TextureView，所以 App 退到后台、屏幕关掉都能继续拍；
 * 电脑端靠 camera 状态消息里的 w/h/rot 建解码器并摆正画面。
 */
class CameraStream(
    private val ctx: Context,
    private val net: NetClient,
    private val onState: (JSONObject) -> Unit,
) {
    companion object {
        private const val TAG = "CameraStream"
        private const val TARGET_W = 1920
        private const val TARGET_H = 1080
        // 1080p30 用 12 Mbps CBR：比原来的 720p/4 Mbps 清晰一档，普通 5GHz Wi-Fi 也扛得住。
        private const val BITRATE = 12_000_000
        private const val FPS = 30
    }

    private val thread = HandlerThread("camera-stream").apply { start() }
    private val handler = Handler(thread.looper)

    private var manager: CameraManager? = null
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var codec: MediaCodec? = null
    private var inputSurface: Surface? = null
    private var drainThread: Thread? = null

    @Volatile
    private var draining = false
    private var generation = 0

    private var facing = "back"
    private var outW = TARGET_W
    private var outH = TARGET_H
    private var rotation = 0

    @Volatile
    var running = false
        private set

    fun start(facing: String = "back") {
        this.facing = if (facing == "front") "front" else "back"
        handler.post { openInternal() }
    }

    fun stop() {
        // 由 BridgeService 统一给电脑发 off，这里只收本地资源，
        // 避免「停止后马上重开」时旧会话的 off 把新会话关掉
        handler.post { closeInternal(notifyPc = false) }
    }

    fun release() {
        handler.post { closeInternal(notifyPc = false) }
        runCatching { thread.quitSafely() }
    }

    // ---------------------------------------------------------------- 打开
    private fun openInternal() {
        closeInternal(notifyPc = true)
        if (ctx.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            onState(
                JSONObject()
                    .put("t", "camera").put("state", "error")
                    .put("msg", "手机端还没给相机权限")
            )
            return
        }
        val mgr = ctx.getSystemService(CameraManager::class.java)
        if (mgr == null) {
            fail("这台手机没有相机服务")
            return
        }
        manager = mgr
        val want = if (facing == "front") CameraCharacteristics.LENS_FACING_FRONT
        else CameraCharacteristics.LENS_FACING_BACK
        val id = runCatching {
            mgr.cameraIdList.firstOrNull {
                mgr.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == want
            } ?: mgr.cameraIdList.firstOrNull()
        }.getOrNull()
        if (id == null) {
            fail("没有找到可用的摄像头")
            return
        }
        val ch = runCatching { mgr.getCameraCharacteristics(id) }.getOrNull()
        if (ch == null) {
            fail("读不到摄像头参数")
            return
        }
        val size = pickSize(ch)
        outW = size.width
        outH = size.height
        rotation = rotationOf(ch, facing)

        if (!startEncoder()) return

        val gen = ++generation
        draining = true
        drainThread = Thread({ drainLoop(gen) }, "camera-drain").apply {
            isDaemon = true
            start()
        }
        runCatching {
            mgr.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(dev: CameraDevice) {
                    device = dev
                    startSession(dev)
                }

                override fun onDisconnected(dev: CameraDevice) {
                    Log.w(TAG, "camera disconnected")
                    runCatching { dev.close() }
                    if (device === dev) device = null
                    closeInternal(notifyPc = true)
                }

                override fun onError(dev: CameraDevice, error: Int) {
                    Log.w(TAG, "camera error $error")
                    runCatching { dev.close() }
                    if (device === dev) device = null
                    fail("相机启动失败（$error）")
                }
            }, handler)
        }.onFailure { fail("打不开摄像头：${it.message ?: "未知错误"}") }
    }

    private fun pickSize(ch: CameraCharacteristics): Size {
        val map = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
        val sizes = runCatching {
            map?.getOutputSizes(MediaCodec::class.java)?.toList()
                ?: map?.getOutputSizes(android.graphics.SurfaceTexture::class.java)?.toList()
        }.getOrNull().orEmpty()
        if (sizes.isEmpty()) return Size(TARGET_W, TARGET_H)
        val landscape = sizes.filter { it.width >= it.height && it.width <= 1920 && it.height <= 1080 }
        return landscape.minByOrNull {
            abs(it.width - TARGET_W) + abs(it.height - TARGET_H)
        } ?: sizes.first()
    }

    /** 传感器方向换算成“画面要顺时针转多少度才是正的”。 */
    private fun rotationOf(ch: CameraCharacteristics, facing: String): Int {
        val sensor = ch.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        val wm = ctx.getSystemService(WindowManager::class.java)
        val display = when (wm?.defaultDisplay?.rotation ?: Surface.ROTATION_0) {
            Surface.ROTATION_90 -> 90
            Surface.ROTATION_180 -> 180
            Surface.ROTATION_270 -> 270
            else -> 0
        }
        return if (facing == "front") (sensor + display) % 360
        else (sensor - display + 360) % 360
    }

    // ---------------------------------------------------------------- 编码
    private fun startEncoder(): Boolean {
        return try {
            val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, outW, outH).apply {
                setInteger(
                    MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface
                )
                setInteger(MediaFormat.KEY_BIT_RATE, BITRATE)
                setInteger(MediaFormat.KEY_FRAME_RATE, FPS)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
                // 每个关键帧都带 SPS/PPS：电脑端中途重开解码器也能立刻出画面
                runCatching {
                    setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1)
                }
                runCatching {
                    setInteger(
                        MediaFormat.KEY_BITRATE_MODE,
                        MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR
                    )
                }
            }
            val c = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            c.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            inputSurface = c.createInputSurface()
            c.start()
            codec = c
            true
        } catch (e: Exception) {
            Log.w(TAG, "encoder failed", e)
            fail("手机编码器启动失败：${e.message ?: e.javaClass.simpleName}")
            false
        }
    }

    private fun startSession(dev: CameraDevice) {
        val surface = inputSurface
        if (surface == null) {
            fail("编码器输入 Surface 不可用")
            return
        }
        runCatching {
            val req = dev.createCaptureRequest(CameraDevice.TEMPLATE_RECORD).apply {
                addTarget(surface)
                set(
                    CaptureRequest.CONTROL_AF_MODE,
                    CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO
                )
                set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
            }
            dev.createCaptureSession(listOf(surface), object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(s: CameraCaptureSession) {
                    session = s
                    runCatching {
                        s.setRepeatingRequest(req.build(), null, handler)
                        running = true
                        onState(
                            JSONObject()
                                .put("t", "camera").put("state", "on")
                                .put("w", outW).put("h", outH)
                                .put("rot", rotation).put("facing", facing)
                        )
                    }.onFailure { fail("相机会话启动失败：${it.message ?: "未知错误"}") }
                }

                override fun onConfigureFailed(s: CameraCaptureSession) {
                    fail("相机会话配置失败")
                }
            }, handler)
        }.onFailure { fail("相机会话创建失败：${it.message ?: "未知错误"}") }
    }

    // ---------------------------------------------------------------- 发送
    private fun drainLoop(gen: Int) {
        val c = codec ?: return
        val info = MediaCodec.BufferInfo()
        var csd: ByteArray? = null
        var sentHeader = false
        var bytes = 0L
        var t0 = SystemClock.elapsedRealtime()
        while (draining && generation == gen) {
            val index = try {
                c.dequeueOutputBuffer(info, 10_000)
            } catch (e: IllegalStateException) {
                break
            }
            if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                val f = runCatching { c.outputFormat }.getOrNull()
                val head = ByteArrayOutputStream()
                for (i in 0 until 2) {
                    val buf: ByteBuffer = f?.getByteBuffer("csd-$i") ?: continue
                    val arr = ByteArray(buf.remaining())
                    buf.get(arr)
                    head.write(arr)
                }
                csd = head.toByteArray().takeIf { it.isNotEmpty() }?.let { toAnnexB(it) }
                continue
            }
            if (index < 0) continue
            if (info.size > 0) {
                val buf = c.getOutputBuffer(index)
                if (buf != null) {
                    val raw = ByteArray(info.size)
                    buf.position(info.offset)
                    buf.get(raw, 0, info.size)
                    var payload = toAnnexB(raw)
                    if (!sentHeader && csd != null) {
                        payload = csd + payload
                        sentHeader = true
                    } else if (!sentHeader) {
                        sentHeader = true
                    }
                    // 链路拥塞时先少发几百毫秒，别把心跳和电脑指令一起堵死
                    net.sendVideo(payload, 0, payload.size)
                    bytes += payload.size
                    val now = SystemClock.elapsedRealtime()
                    if (now - t0 > 1000) {
                        Log.d(TAG, "camera ${bytes * 1000 / (now - t0)} B/s")
                        bytes = 0
                        t0 = now
                    }
                }
            }
            runCatching { c.releaseOutputBuffer(index, false) }
        }
    }

    /** 有的编码器输出 AVCC（4 字节长度前缀），统一改写成 Annex-B 起始码。 */
    private fun toAnnexB(src: ByteArray): ByteArray {
        if (src.size >= 4 && src[0].toInt() == 0 && src[1].toInt() == 0 &&
            src[2].toInt() == 0 && src[3].toInt() == 1
        ) return src
        val out = ByteArrayOutputStream(src.size + 16)
        var i = 0
        while (i + 4 <= src.size) {
            val len = ((src[i].toInt() and 0xFF) shl 24) or
                ((src[i + 1].toInt() and 0xFF) shl 16) or
                ((src[i + 2].toInt() and 0xFF) shl 8) or
                (src[i + 3].toInt() and 0xFF)
            if (len <= 0 || i + 4 + len > src.size) return src
            out.write(byteArrayOf(0, 0, 0, 1))
            out.write(src, i + 4, len)
            i += 4 + len
        }
        return if (out.size() == 0) src else out.toByteArray()
    }

    // ---------------------------------------------------------------- 收尾
    private fun fail(text: String) {
        Log.w(TAG, text)
        onState(JSONObject().put("t", "camera").put("state", "error").put("msg", text))
        closeInternal(notifyPc = false)
    }

    private fun closeInternal(notifyPc: Boolean) {
        val wasRunning = running
        running = false
        draining = false
        generation++
        runCatching { session?.stopRepeating() }
        runCatching { session?.close() }
        session = null
        runCatching { device?.close() }
        device = null
        drainThread?.let { runCatching { it.join(400) } }
        drainThread = null
        runCatching { codec?.stop() }
        runCatching { codec?.release() }
        codec = null
        runCatching { inputSurface?.release() }
        inputSurface = null
        if (notifyPc && wasRunning) {
            runCatching {
                onState(JSONObject().put("t", "camera").put("state", "off"))
            }
        }
    }
}
