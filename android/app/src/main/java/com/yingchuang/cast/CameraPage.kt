package com.yingchuang.cast

import android.Manifest
import android.content.ContentUris
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.SurfaceTexture
import android.graphics.drawable.GradientDrawable
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.provider.MediaStore
import android.util.Size
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.Toast

/**
 * 手机端内嵌相机页：照原生相机的样子做全屏取景 + 底部快门/相册/翻转。
 *
 * 这一版只交付界面与实时预览：快门是空动作（留了 onShutter 钩子），
 * 顶部右侧也预留了 futureSlot 给后续的闪光灯、比例、美颜等功能。
 */
class CameraPage(private val host: MainActivity) : TabPage(host) {

    companion object {
        const val REQ_CAMERA = 51
    }

    private val root = FrameLayout(host)
    private val preview = TextureView(host)
    private val thumb = ImageView(host)
    private val thumbBox = FrameLayout(host)
    private val flash = View(host)
    private val futureSlot = LinearLayout(host)

    private val thread = HandlerThread("camera-page").apply { start() }
    private val camHandler = Handler(thread.looper)

    private var camera: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var usingBack = true
    private var opening = false
    private var previewSize: Size? = null
    private var previewRotation = 90
    private var lastPhoto: Uri? = null

    override val view: View = root

    init {
        root.setBackgroundColor(Color.BLACK)

        // ---------------------------------------------------------- 取景
        preview.layoutParams = FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        )
        preview.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(st: SurfaceTexture, w: Int, h: Int) {
                applyTransform(w, h)
                open()
            }

            override fun onSurfaceTextureSizeChanged(st: SurfaceTexture, w: Int, h: Int) {
                applyTransform(w, h)
            }

            override fun onSurfaceTextureDestroyed(st: SurfaceTexture): Boolean {
                close()
                return true
            }

            override fun onSurfaceTextureUpdated(st: SurfaceTexture) {}
        }
        root.addView(preview)

        // ---------------------------------------------------------- 顶栏
        val top = LinearLayout(host).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(Ui.dp(host, 16), Ui.dp(host, 14), Ui.dp(host, 16), 0)
        }
        top.addView(circleButton("chevron", 40, rotate = 180f) { host.goBackFromCamera() }, LinearLayout.LayoutParams(
            Ui.dp(host, 40), Ui.dp(host, 40)
        ))
        top.addView(View(host), LinearLayout.LayoutParams(0, 1, 1f))
        // 后续闪光灯/比例/设置放这里，先占住右上角的位置
        futureSlot.orientation = LinearLayout.HORIZONTAL
        futureSlot.gravity = Gravity.CENTER_VERTICAL
        top.addView(
            futureSlot,
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, Ui.dp(host, 40))
        )
        root.addView(top, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { gravity = Gravity.TOP })

        // ---------------------------------------------------------- 底部黑条
        val bar = FrameLayout(host).apply {
            setBackgroundColor(Color.BLACK)
            // 底部留一点安全区，全面屏手势条不压住按钮
            setPadding(0, 0, 0, Ui.dp(host, 26))
        }
        val barRow = FrameLayout(host)
        bar.addView(barRow, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(host, 96)
        ))

        // 左下：相册缩略图
        thumbBox.background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(0xFF15191F.toInt())
            setStroke(Ui.dp(host, 1.6f), 0xCCFFFFFF.toInt())
        }
        thumb.scaleType = ImageView.ScaleType.CENTER_CROP
        thumb.setBackgroundColor(0xFF15191F.toInt())
        thumb.clipToOutline = true
        thumb.outlineProvider = object : ViewOutlineProvider() {
            override fun getOutline(v: View, outline: android.graphics.Outline) {
                outline.setOval(0, 0, v.width, v.height)
            }
        }
        thumbBox.addView(thumb, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ).apply { setMargins(Ui.dp(host, 2), Ui.dp(host, 2), Ui.dp(host, 2), Ui.dp(host, 2)) })
        val thumbIcon = IconView(host, "image", 22, 0xCCFFFFFF.toInt(), 1.6f)
        thumbBox.addView(thumbIcon, FrameLayout.LayoutParams(
            Ui.dp(host, 22), Ui.dp(host, 22)
        ).apply { gravity = Gravity.CENTER })
        thumbBox.isClickable = true
        thumbBox.setOnClickListener { openGallery() }
        barRow.addView(thumbBox, FrameLayout.LayoutParams(
            Ui.dp(host, 54), Ui.dp(host, 54)
        ).apply {
            gravity = Gravity.START or Gravity.CENTER_VERTICAL
            leftMargin = Ui.dp(host, 38)
        })

        // 中间：快门
        val shutter = ShutterView(host) { onShutter() }
        barRow.addView(shutter, FrameLayout.LayoutParams(
            Ui.dp(host, 78), Ui.dp(host, 78)
        ).apply { gravity = Gravity.CENTER })

        // 右下：前后摄切换
        barRow.addView(circleButton("flip-camera", 52) { switchCamera() }, FrameLayout.LayoutParams(
            Ui.dp(host, 52), Ui.dp(host, 52)
        ).apply {
            gravity = Gravity.END or Gravity.CENTER_VERTICAL
            rightMargin = Ui.dp(host, 38)
        })

        // 底部留一点安全区，全面屏手势条不压住按钮
        root.addView(bar, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { gravity = Gravity.BOTTOM })

        // 快门按下时的白闪，纯视觉反馈
        flash.setBackgroundColor(Color.WHITE)
        flash.alpha = 0f
        flash.isClickable = false
        root.addView(flash, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ))

        loadThumb()
    }

    // ---------------------------------------------------------------- 生命周期
    override fun onShow() {
        loadThumb()
        if (host.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            host.requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_CAMERA)
            return
        }
        if (preview.isAvailable) open()
    }

    override fun onHide() {
        close()
    }

    // ---------------------------------------------------------------- 相机
    private fun pickCameraId(): String? {
        val mgr = host.getSystemService(CameraManager::class.java) ?: return null
        val want = if (usingBack) CameraCharacteristics.LENS_FACING_BACK
        else CameraCharacteristics.LENS_FACING_FRONT
        return runCatching {
            mgr.cameraIdList.firstOrNull {
                mgr.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == want
            } ?: mgr.cameraIdList.firstOrNull()
        }.getOrNull()
    }

    private fun open() {
        if (opening || camera != null) return
        if (!preview.isAvailable) return
        if (host.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        val id = pickCameraId() ?: return
        val mgr = host.getSystemService(CameraManager::class.java) ?: return
        opening = true
        runCatching {
            mgr.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(dev: CameraDevice) {
                    camera = dev
                    startSession(dev)
                }

                override fun onDisconnected(dev: CameraDevice) {
                    runCatching { dev.close() }
                    if (camera === dev) camera = null
                    opening = false
                }

                override fun onError(dev: CameraDevice, error: Int) {
                    runCatching { dev.close() }
                    if (camera === dev) camera = null
                    opening = false
                }
            }, camHandler)
        }.onFailure { opening = false }
    }

    private fun startSession(dev: CameraDevice) {
        val st = preview.surfaceTexture
        if (st == null) {
            opening = false
            return
        }
        val size = previewSize ?: Size(preview.width.coerceAtLeast(1), preview.height.coerceAtLeast(1))
        st.setDefaultBufferSize(size.width, size.height)
        val surface = Surface(st)
        runCatching {
            val req = dev.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                addTarget(surface)
                set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
            }
            dev.createCaptureSession(listOf(surface), object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(s: CameraCaptureSession) {
                    session = s
                    runCatching { s.setRepeatingRequest(req.build(), null, camHandler) }
                    opening = false
                }

                override fun onConfigureFailed(s: CameraCaptureSession) {
                    opening = false
                }
            }, camHandler)
        }.onFailure { opening = false }
    }

    private fun switchCamera() {
        usingBack = !usingBack
        close()
        preview.scaleX = if (usingBack) 1f else -1f
        applyTransform(preview.width, preview.height)
        preview.postDelayed({ open() }, 120)
    }

    private fun close() {
        runCatching { session?.close() }
        session = null
        runCatching { camera?.close() }
        camera = null
        opening = false
    }

    /** 取景按「填满屏幕、裁掉多余」缩放，避免预览被拉扁。 */
    private fun applyTransform(w: Int, h: Int) {
        val mgr = host.getSystemService(CameraManager::class.java) ?: return
        val id = pickCameraId() ?: return
        val ch = runCatching { mgr.getCameraCharacteristics(id) }.getOrNull() ?: return
        val map = runCatching {
            ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
        }.getOrNull() ?: return
        // 传感器方向和屏幕方向：竖屏拿手机时后摄要转 90°，前摄转 270°。
        val sensor = ch.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        previewRotation = if (usingBack) sensor else (sensor + 360) % 360
        val rotated = previewRotation % 180 != 0
        val target = w.toFloat() / h.toFloat()
        val sizes = map.getOutputSizes(SurfaceTexture::class.java) ?: return
        // 按“转正之后”的比例挑，否则会挑到一条横着的 16:9，
        // 再按屏幕高度硬拉，画面就会被放得特别大、只剩中间一小块。
        val best = sizes
            .filter { it.width <= 1920 && it.height <= 1920 }
            .minByOrNull {
                val aspect = if (rotated) it.height.toFloat() / it.width
                else it.width.toFloat() / it.height
                kotlin.math.abs(aspect - target)
            } ?: return
        previewSize = best
        val viewRect = RectF(0f, 0f, w.toFloat(), h.toFloat())
        val bufW = if (rotated) best.height.toFloat() else best.width.toFloat()
        val bufH = if (rotated) best.width.toFloat() else best.height.toFloat()
        val bufferRect = RectF(0f, 0f, bufW, bufH)
        bufferRect.offset(viewRect.centerX() - bufferRect.centerX(), viewRect.centerY() - bufferRect.centerY())
        val m = Matrix()
        m.setRectToRect(viewRect, bufferRect, Matrix.ScaleToFit.FILL)
        val scale = maxOf(w.toFloat() / bufW, h.toFloat() / bufH)
        m.postScale(scale, scale, viewRect.centerX(), viewRect.centerY())
        m.postRotate(previewRotation.toFloat(), viewRect.centerX(), viewRect.centerY())
        preview.setTransform(m)
    }

    // ---------------------------------------------------------------- 底部动作
    /** 拍照留的钩子：这一版只做取景，后续接拍照/录像从这里进。 */
    private fun onShutter() {
        flash.animate().cancel()
        flash.alpha = 0.65f
        flash.animate().alpha(0f).setDuration(180).start()
    }

    private fun openGallery() {
        val uri = lastPhoto
        val intent = if (uri != null) {
            Intent(Intent.ACTION_VIEW).setDataAndType(uri, "image/*")
        } else {
            Intent(Intent.ACTION_PICK, MediaStore.Images.Media.EXTERNAL_CONTENT_URI)
        }
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        runCatching { host.startActivity(intent) }
            .onFailure { Toast.makeText(host, "打不开相册", Toast.LENGTH_SHORT).show() }
    }

    private fun loadThumb() {
        val perm = if (Build.VERSION.SDK_INT >= 33) Manifest.permission.READ_MEDIA_IMAGES
        else Manifest.permission.READ_EXTERNAL_STORAGE
        if (host.checkSelfPermission(perm) != PackageManager.PERMISSION_GRANTED) return
        runCatching {
            val proj = arrayOf(MediaStore.Images.Media._ID)
            host.contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                proj, null, null,
                "${MediaStore.Images.Media.DATE_ADDED} DESC"
            )?.use { c ->
                if (c.moveToFirst()) {
                    val id = c.getLong(0)
                    val uri = ContentUris.withAppendedId(
                        MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id
                    )
                    lastPhoto = uri
                    thumb.setImageURI(uri)
                }
            }
        }
    }

    // ---------------------------------------------------------------- 小部件
    /** 底部两侧的圆形按钮：半透明黑底 + 白描边，和原生相机一致。 */
    private fun circleButton(
        icon: String,
        size: Int,
        rotate: Float = 0f,
        onClick: () -> Unit,
    ): FrameLayout =
        FrameLayout(host).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(0x66000000)
                setStroke(Ui.dp(host, 1.4f), 0xE6FFFFFF.toInt())
            }
            isClickable = true
            setOnClickListener { onClick() }
            val iv = IconView(host, icon, (size * 0.46f).toInt(), 0xFFFFFFFF.toInt(), 1.9f)
            iv.rotation = rotate
            addView(iv, FrameLayout.LayoutParams(
                Ui.dp(host, (size * 0.46f).toInt()), Ui.dp(host, (size * 0.46f).toInt())
            ).apply { gravity = Gravity.CENTER })
        }

    /** 原生相机那种双层快门：外圈描边、内圈实心，按下缩一下。 */
    private class ShutterView(ctx: android.content.Context, private val onTap: () -> Unit) : View(ctx) {
        private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = Color.WHITE
            strokeWidth = Ui.dp(ctx, 3.2f).toFloat()
        }
        private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = Color.WHITE
        }

        init {
            isClickable = true
            setOnClickListener {
                animate().scaleX(0.92f).scaleY(0.92f).setDuration(70)
                    .withEndAction {
                        animate().scaleX(1f).scaleY(1f).setDuration(110).start()
                        onTap()
                    }.start()
            }
        }

        override fun onDraw(canvas: android.graphics.Canvas) {
            val cx = width / 2f
            val cy = height / 2f
            val r = minOf(cx, cy)
            canvas.drawCircle(cx, cy, r - ring.strokeWidth / 2f, ring)
            canvas.drawCircle(cx, cy, r - Ui.dp(context, 9f), fill)
        }
    }
}
