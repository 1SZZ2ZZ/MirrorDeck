package com.yingchuang.cast

import android.os.Looper
import android.util.Log
import org.json.JSONObject
import java.io.DataInputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 与 PC 端的连接。帧格式：[1B type][4B length 大端][payload]
 *
 * 注意：任何一次写失败都必须上报 onDisconnected。以前写失败只是悄悄 close，
 * 结果手机界面永远停在“正在投屏”，用户完全看不出链路已经断了。
 */
class NetClient(private val listener: Listener) {

    interface Listener {
        fun onJson(msg: JSONObject)
        fun onDisconnected(reason: String)
        /** 电脑端发来的文件块（type 4），由 FileReceiver 落盘。 */
        fun onFileFrame(data: ByteArray) {}
        /** 电脑端发来的系统声音 PCM（type 6）。 */
        fun onPcAudio(data: ByteArray) {}
    }

    companion object {
        private const val TAG = "NetClient"
        const val T_JSON = 1
        const val T_VIDEO = 2
        const val T_AUDIO = 3
        /** 文件块：payload 首字节是子类型（0=开始 1=数据 2=结束），详见 FileWire。 */
        const val T_FILE = 4
        /** 图片块：payload = 4B 序号 + 数据，电脑端取相册原图用。 */
        const val T_IMAGE = 5
        /** 电脑声音 PCM（48 kHz / 16-bit / 立体声），手机 AudioTrack 直接播放。 */
        const val T_PC_AUDIO = 6
    }

    private var socket: Socket? = null
    private var out: OutputStream? = null
    private val writeLock = Any()
    private val alive = AtomicBoolean(false)
    private val notified = AtomicBoolean(false)
    /** 主线程上绝不直接碰 socket，兜底挪到这里排队写。 */
    private val bg = Executors.newSingleThreadExecutor { r ->
        Thread(r, "net-bg").apply { isDaemon = true }
    }

    @Volatile
    var connected = false
        private set

    var videoBytes = 0L
        private set

    fun connect(host: String, port: Int, timeoutMs: Int = 6000): Boolean {
        close()
        return try {
            val s = Socket()
            s.tcpNoDelay = true
            s.keepAlive = true
            s.connect(InetSocketAddress(host, port), timeoutMs)
            socket = s
            out = s.getOutputStream()
            notified.set(false)
            alive.set(true)
            connected = true
            Thread({ readLoop(s) }, "net-read").apply { isDaemon = true; start() }
            true
        } catch (e: Exception) {
            Log.w(TAG, "connect failed", e)
            false
        }
    }

    private fun readLoop(s: Socket) {
        try {
            val input = DataInputStream(s.getInputStream())
            val head = ByteArray(5)
            while (alive.get()) {
                input.readFully(head)
                val type = head[0].toInt() and 0xFF
                val len = ((head[1].toInt() and 0xFF) shl 24) or
                    ((head[2].toInt() and 0xFF) shl 16) or
                    ((head[3].toInt() and 0xFF) shl 8) or
                    (head[4].toInt() and 0xFF)
                if (len <= 0 || len > 8 * 1024 * 1024) throw IllegalStateException("帧长度异常 $len")
                val payload = ByteArray(len)
                input.readFully(payload)
                if (type == T_JSON) {
                    runCatching { listener.onJson(JSONObject(String(payload, Charsets.UTF_8))) }
                } else if (type == T_FILE) {
                    runCatching { listener.onFileFrame(payload) }
                } else if (type == T_PC_AUDIO) {
                    runCatching { listener.onPcAudio(payload) }
                }
            }
        } catch (e: Exception) {
            if (alive.get()) fail("读取失败：${e.message ?: e.javaClass.simpleName}")
        }
    }

    /** 连接已死：通知一次，然后把资源收掉。 */
    private fun fail(reason: String) {
        if (!notified.compareAndSet(false, true)) return
        alive.set(false)
        connected = false
        runCatching { socket?.close() }
        socket = null
        out = null
        Log.w(TAG, "connection lost: $reason")
        runCatching { listener.onDisconnected(reason) }
    }

    fun sendJson(obj: JSONObject) = send(T_JSON, obj.toString().toByteArray(Charsets.UTF_8))

    fun sendVideo(data: ByteArray, offset: Int, len: Int) {
        videoBytes += len.toLong()
        send(T_VIDEO, data, offset, len)
    }

    fun sendAudio(data: ByteArray, offset: Int, len: Int) = send(T_AUDIO, data, offset, len)

    /** 文件块，和视频共用一条连接、同一把写锁，保证不会把帧切碎。 */
    fun sendFileFrame(data: ByteArray, offset: Int, len: Int) = send(T_FILE, data, offset, len)

    /** 相册原图分块，同样走那把写锁，跟在 photo-head 后面顺序发出。 */
    fun sendImage(data: ByteArray, offset: Int, len: Int) = send(T_IMAGE, data, offset, len)

    private fun send(type: Int, data: ByteArray, offset: Int = 0, len: Int = data.size) {
        if (!alive.get()) return
        // 主线程写 socket 会直接抛 NetworkOnMainThreadException，
        // 之前就是因为 startProjection 在主线程发了一次 "start"，整条连接被判死。
        if (Looper.myLooper() == Looper.getMainLooper()) {
            val copy = if (offset == 0 && len == data.size) data else data.copyOfRange(offset, offset + len)
            runCatching { bg.execute { sendNow(type, copy, 0, copy.size) } }
            return
        }
        sendNow(type, data, offset, len)
    }

    private fun sendNow(type: Int, data: ByteArray, offset: Int, len: Int) {
        if (!alive.get()) return
        val o = out ?: return
        try {
            synchronized(writeLock) {
                val head = ByteArray(5)
                head[0] = type.toByte()
                head[1] = ((len ushr 24) and 0xFF).toByte()
                head[2] = ((len ushr 16) and 0xFF).toByte()
                head[3] = ((len ushr 8) and 0xFF).toByte()
                head[4] = (len and 0xFF).toByte()
                o.write(head)
                o.write(data, offset, len)
                o.flush()
            }
        } catch (e: Exception) {
            fail("发送失败：${e.message ?: e.javaClass.simpleName}")
        }
    }

    /** 主动关闭（用户停止投屏、重启会话），不触发断开回调。 */
    fun close() {
        alive.set(false)
        connected = false
        runCatching { socket?.close() }
        socket = null
        out = null
    }
}
