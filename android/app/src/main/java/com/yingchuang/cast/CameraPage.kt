package com.yingchuang.cast

import android.Manifest
import android.content.ContentUris
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.drawable.GradientDrawable
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.ExifInterface
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Size
import android.view.Gravity
import android.view.MotionEvent
import android.view.Surface
import android.view.View
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.Toast
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * 手机端内嵌相机页：CameraX 负责取景和静态拍照，旋转统一交给
 * CameraRotationController，保证 Preview 和 ImageCapture 使用同一个方向。
 */
class CameraPage(private val host: MainActivity) : TabPage(host) {

    companion object {
        const val REQ_CAMERA = 51
    }

    private val root = FrameLayout(host)
    private val previewView = PreviewView(host)
    private val thumb = ImageView(host)
    private val thumbBox = FrameLayout(host)
    private val thumbIcon = IconView(host, "image", 20, 0xD9FFFFFF.toInt(), 1.5f)
    private val flash = View(host)
    private val futureSlot = LinearLayout(host)

    private var provider: ProcessCameraProvider? = null
    private var camera: Camera? = null
    private var imageCapture: ImageCapture? = null
    private var focusRing: View? = null
    private val prefs = PhonePrefs.of(host)
    private var rotationController: CameraRotationController? = null

    private var usingBack = true
    private var starting = false
    private var switching = false
    private var pageVisible = false
    @Volatile
    private var capturing = false
    private var lastPhoto: Uri? = null

    private val mainExecutor by lazy { ContextCompat.getMainExecutor(host) }
    private val saveExec = Executors.newSingleThreadExecutor()

    override val view: View = root

    init {
        root.setBackgroundColor(Color.BLACK)

        // ---------------------------------------------------------- 取景
        // 预览铺满屏幕，照片仍由 ImageCapture 输出完整传感器画面。
        previewView.layoutParams = FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        )
        previewView.scaleType = PreviewView.ScaleType.FILL_CENTER
        // TextureView 模式支持 rotationY 翻转动画；SurfaceView 在部分机型上做不了这个变换。
        previewView.implementationMode = PreviewView.ImplementationMode.COMPATIBLE
        previewView.setBackgroundColor(Color.BLACK)
        previewView.setOnTouchListener { _, event ->
            if (event.action == MotionEvent.ACTION_UP) {
                focusAt(event.x, event.y)
            }
            true
        }
        root.addView(previewView)

        // ---------------------------------------------------------- 顶部压暗
        root.addView(View(host).apply {
            background = GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                intArrayOf(0xB8000000.toInt(), 0x00000000)
            )
        }, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(host, 150)
        ).apply { gravity = Gravity.TOP })

        // ---------------------------------------------------------- 顶栏
        val top = LinearLayout(host).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(Ui.dp(host, 16), Ui.dp(host, 10), Ui.dp(host, 16), 0)
        }
        top.addView(
            circleButton("chevron", 44, rotate = 180f) { host.goBackFromCamera() },
            LinearLayout.LayoutParams(Ui.dp(host, 44), Ui.dp(host, 44))
        )
        top.addView(View(host), LinearLayout.LayoutParams(0, 1, 1f))

        val title = Ui.text(host, "相机", 13.5f, 0xE6FFFFFF.toInt(), true).apply {
            gravity = Gravity.CENTER
            letterSpacing = 0.16f
            background = Ui.ink(host, 0x4D000000, 18f, 1, 0x26FFFFFF)
            setPadding(Ui.dp(host, 14), Ui.dp(host, 7), Ui.dp(host, 14), Ui.dp(host, 7))
        }
        top.addView(title)

        top.addView(View(host), LinearLayout.LayoutParams(0, 1, 1f))
        // 右侧留出和返回键等宽的位置，标题才真正居中；后续功能也可以放这里。
        futureSlot.orientation = LinearLayout.HORIZONTAL
        futureSlot.gravity = Gravity.CENTER_VERTICAL
        top.addView(
            futureSlot,
            LinearLayout.LayoutParams(Ui.dp(host, 44), Ui.dp(host, 44))
        )
        root.addView(top, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { gravity = Gravity.TOP })

        // ---------------------------------------------------------- 底部渐变
        root.addView(View(host).apply {
            background = GradientDrawable(
                GradientDrawable.Orientation.BOTTOM_TOP,
                intArrayOf(0xF2000000.toInt(), 0xB3000000.toInt(), 0x00000000)
            )
        }, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(host, 250)
        ).apply { gravity = Gravity.BOTTOM })

        // ---------------------------------------------------------- 相册缩略图
        thumbBox.background = Ui.ink(host, 0x9910151B.toInt(), 16f, 1, 0x80FFFFFF.toInt())
        thumbBox.elevation = Ui.dp(host, 5).toFloat()
        thumb.scaleType = ImageView.ScaleType.CENTER_CROP
        thumb.setBackgroundColor(0xFF10151B.toInt())
        thumb.clipToOutline = true
        thumb.outlineProvider = object : ViewOutlineProvider() {
            override fun getOutline(v: View, outline: android.graphics.Outline) {
                val r = Ui.dp(host, 14).toFloat()
                outline.setRoundRect(0, 0, v.width, v.height, r)
            }
        }
        thumbBox.addView(thumb, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ).apply { setMargins(Ui.dp(host, 2), Ui.dp(host, 2), Ui.dp(host, 2), Ui.dp(host, 2)) })
        thumbBox.addView(thumbIcon, FrameLayout.LayoutParams(
            Ui.dp(host, 20), Ui.dp(host, 20)
        ).apply { gravity = Gravity.CENTER })
        thumbBox.isClickable = true
        thumbBox.setOnClickListener { openGallery() }

        // ---------------------------------------------------------- 底部控制
        fun side(v: View, label: String, size: Int): LinearLayout =
            LinearLayout(host).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                addView(v, LinearLayout.LayoutParams(Ui.dp(host, size), Ui.dp(host, size)))
                addView(Ui.text(host, label, 9.5f, 0x8CFFFFFF.toInt()).apply {
                    gravity = Gravity.CENTER
                    setPadding(0, Ui.dp(host, 5), 0, 0)
                })
            }

        val shutter = ShutterView(host) { onShutter() }
        val flip = circleButton("flip-camera-alt", 50) { switchCamera() }

        val controls = LinearLayout(host).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(Ui.dp(host, 24), 0, Ui.dp(host, 24), Ui.dp(host, 24))
        }
        controls.addView(
            side(thumbBox, "相册", 54),
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        )
        controls.addView(
            side(shutter, "拍照", 86),
            LinearLayout.LayoutParams(Ui.dp(host, 120), ViewGroup.LayoutParams.WRAP_CONTENT)
        )
        controls.addView(
            side(flip, "翻转", 50),
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        )
        root.addView(controls, FrameLayout.LayoutParams(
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
        pageVisible = true
        loadThumb()
        if (host.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            host.requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_CAMERA)
            return
        }
        startCamera()
    }

    override fun onHide() {
        pageVisible = false
        stopCamera()
    }

    // ---------------------------------------------------------------- CameraX
    private fun startCamera() {
        if (starting) return
        if (host.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return

        provider?.let {
            bindCamera(it)
            return
        }

        starting = true
        val future = ProcessCameraProvider.getInstance(host)
        future.addListener({
            starting = false
            if (!pageVisible) return@addListener
            val p = runCatching { future.get() }.getOrNull()
            if (p == null) {
                Toast.makeText(host, "相机服务启动失败", Toast.LENGTH_SHORT).show()
                return@addListener
            }
            provider = p
            bindCamera(p)
        }, mainExecutor)
    }

    private fun bindCamera(p: ProcessCameraProvider) {
        if (!pageVisible) return
        val selector = if (usingBack) {
            CameraSelector.DEFAULT_BACK_CAMERA
        } else {
            CameraSelector.DEFAULT_FRONT_CAMERA
        }

        // 取景默认 1080p 流畅；设置里可切 4K，拍照单独走 4K 高画质。
        // 如果机型同时开 4K 取景 + 4K 拍照会绑失败，就逐级退回 1080p，避免相机页打不开。
        fun buildPreview(target: Size): Preview = Preview.Builder()
            .setResolutionSelector(
                ResolutionSelector.Builder()
                    .setResolutionStrategy(
                        ResolutionStrategy(
                            target,
                            ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER
                        )
                    )
                    .build()
            )
            .build()
            .also { it.setSurfaceProvider(previewView.surfaceProvider) }

        fun buildCapture(photo4k: Boolean): ImageCapture = ImageCapture.Builder()
            .setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY)
            .setJpegQuality(prefs.cameraPhotoQuality)
            .setResolutionSelector(
                ResolutionSelector.Builder()
                    .setResolutionStrategy(
                        ResolutionStrategy(
                            if (photo4k) Size(3840, 2160) else Size(1920, 1080),
                            ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER
                        )
                    )
                    .build()
            )
            .build()

        class Attempt(val preview: Size, val photo4k: Boolean, val note: String?)

        val previewTarget = if (prefs.cameraPreview4k) Size(3840, 2160) else Size(1920, 1080)
        val attempts = mutableListOf(
            Attempt(previewTarget, prefs.cameraPhoto4k, null)
        )
        if (prefs.cameraPreview4k) {
            attempts += Attempt(
                Size(1920, 1080), prefs.cameraPhoto4k,
                "该机型不支持 4K 取景，已切回 1080p"
            )
        }
        if (prefs.cameraPhoto4k) {
            attempts += Attempt(
                Size(1920, 1080), false,
                "该机型不支持 4K 拍照，已切回 1080p"
            )
        }

        var lastError: Exception? = null
        for (attempt in attempts) {
            val preview = buildPreview(attempt.preview)
            val capture = buildCapture(attempt.photo4k)
            try {
                p.unbindAll()
                camera = p.bindToLifecycle(host, selector, preview, capture)
            } catch (e: Exception) {
                lastError = e
                continue
            }

            if (attempt.note != null) {
                prefs.cameraPreview4k = attempt.preview.width >= 3840
                prefs.cameraPhoto4k = attempt.photo4k
                Toast.makeText(host, attempt.note, Toast.LENGTH_SHORT).show()
            }
            imageCapture = capture
            rotationController?.stop()
            rotationController = CameraRotationController(host, previewView).also {
                it.start()
                it.bind(preview, capture)
            }
            return
        }

        Toast.makeText(
            host,
            "打开相机失败：${lastError?.message ?: lastError?.javaClass?.simpleName ?: "未知错误"}",
            Toast.LENGTH_SHORT
        ).show()
    }

    private fun stopCamera() {
        rotationController?.stop()
        rotationController = null
        provider?.unbindAll()
        camera = null
        imageCapture = null
        focusRing?.let { runCatching { root.removeView(it) } }
        focusRing = null
    }

    private fun switchCamera() {
        if (switching) return
        switching = true
        // 先做半圈翻转，翻到背面时再换镜头，最后补完另外半圈；
        // 画面中心翻转，看起来像镜头真的转过去了，而不是硬切。
        previewView.animate()
            .rotationY(180f)
            .setDuration(170L)
            .withEndAction {
                usingBack = !usingBack
                stopCamera()
                startCamera()
                previewView.rotationY = 180f
                previewView.animate()
                    .rotationY(360f)
                    .setDuration(210L)
                    .withEndAction {
                        previewView.rotationY = 0f
                        switching = false
                    }
                    .start()
            }
            .start()
    }

    /**
     * 点按对焦：预览糊不一定是分辨率问题，很多时候是最近对焦没落到位。
     * 同时触发 AF + AE，让画面在对焦的瞬间也校正曝光。
     */
    private fun focusAt(x: Float, y: Float) {
        val cam = camera ?: return
        val point = previewView.meteringPointFactory.createPoint(x, y)
        val action = FocusMeteringAction.Builder(
            point,
            FocusMeteringAction.FLAG_AF or FocusMeteringAction.FLAG_AE
        ).setAutoCancelDuration(3, TimeUnit.SECONDS).build()
        runCatching { cam.cameraControl.startFocusAndMetering(action) }
        showFocusRing(x, y)
    }

    private fun showFocusRing(x: Float, y: Float) {
        focusRing?.let { runCatching { root.removeView(it) } }
        val size = Ui.dp(host, 64)
        val ring = View(host).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.TRANSPARENT)
                setStroke(Ui.dp(host, 1.5f), 0xD95FC7D6.toInt())
            }
            alpha = 0f
            scaleX = 0.76f
            scaleY = 0.76f
        }
        val lp = FrameLayout.LayoutParams(size, size).apply {
            leftMargin = (x - size / 2f).toInt()
            topMargin = (y - size / 2f).toInt()
        }
        root.addView(ring, lp)
        focusRing = ring
        ring.animate()
            .alpha(1f).scaleX(1f).scaleY(1f).setDuration(120)
            .withEndAction {
                ring.animate()
                    .alpha(0f).scaleX(1.18f).scaleY(1.18f).setDuration(420)
                    .withEndAction {
                        runCatching { root.removeView(ring) }
                        if (focusRing === ring) focusRing = null
                    }
                    .start()
            }
            .start()
    }

    // ---------------------------------------------------------------- 拍照
    private fun onShutter() {
        if (capturing) return
        val capture = imageCapture
        if (capture == null) {
            Toast.makeText(host, "相机还没准备好，稍等一下再拍", Toast.LENGTH_SHORT).show()
            return
        }

        flash.animate().cancel()
        flash.alpha = 0.65f
        flash.animate().alpha(0f).setDuration(180).start()

        capturing = true
        val fallbackOrientation = jpegOrientation()
        val name = "MirrorDeck_" + SimpleDateFormat(
            "yyyyMMdd_HHmmss_SSS", Locale.US
        ).format(java.util.Date()) + ".jpg"

        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, name)
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            put(
                MediaStore.Images.Media.RELATIVE_PATH,
                Environment.DIRECTORY_PICTURES + "/MirrorDeck"
            )
            put(MediaStore.Images.Media.IS_PENDING, 1)
        }

        val output = ImageCapture.OutputFileOptions.Builder(
            host.contentResolver,
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
            values
        ).build()

        capture.takePicture(
            output,
            mainExecutor,
            object : ImageCapture.OnImageSavedCallback {
                override fun onImageSaved(results: ImageCapture.OutputFileResults) {
                    val uri = results.savedUri
                    if (uri == null) {
                        capturing = false
                        Toast.makeText(host, "照片已拍下，但相册没有返回文件", Toast.LENGTH_SHORT).show()
                        return
                    }
                    saveExec.execute { finishPhoto(uri, fallbackOrientation) }
                }

                override fun onError(exception: ImageCaptureException) {
                    capturing = false
                    Toast.makeText(
                        host,
                        "拍照失败：${exception.message ?: "相机忙"}",
                        Toast.LENGTH_SHORT
                    ).show()
                }
            }
        )
    }

    /**
     * CameraX 的 ImageCapture.targetRotation 是屏幕旋转，不一定是 JPEG 的物理方向；
     * 当相机没有写 EXIF 时，用传感器方向 + 当前屏幕旋转算一个兜底角度。
     */
    private fun jpegOrientation(): Int {
        val mgr = host.getSystemService(CameraManager::class.java) ?: return 0
        val want = if (usingBack) {
            CameraCharacteristics.LENS_FACING_BACK
        } else {
            CameraCharacteristics.LENS_FACING_FRONT
        }
        val id = runCatching {
            mgr.cameraIdList.firstOrNull {
                mgr.getCameraCharacteristics(it)
                    .get(CameraCharacteristics.LENS_FACING) == want
            } ?: mgr.cameraIdList.firstOrNull()
        }.getOrNull() ?: return 0
        val sensor = runCatching {
            mgr.getCameraCharacteristics(id)
                .get(CameraCharacteristics.SENSOR_ORIENTATION)
        }.getOrNull() ?: 90

        @Suppress("DEPRECATION")
        val display = when (host.windowManager.defaultDisplay.rotation) {
            Surface.ROTATION_90 -> 90
            Surface.ROTATION_180 -> 180
            Surface.ROTATION_270 -> 270
            else -> 0
        }
        return if (usingBack) (sensor - display + 360) % 360
        else (sensor + display) % 360
    }

    /**
     * CameraX 已经按 targetRotation 写入了 JPEG 方向；这里再按 EXIF 把像素真正
     * 转正，兼容不读取 EXIF 的相册。最后清除 IS_PENDING，照片才会出现在相册。
     */
    private fun finishPhoto(uri: Uri, fallbackOrientation: Int) {
        try {
            val raw = host.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                ?: throw IllegalStateException("读不到刚拍的照片")
            val bytes = runCatching { uprightJpeg(raw, fallbackOrientation) }.getOrDefault(raw)

            host.contentResolver.openOutputStream(uri, "wt")?.use { it.write(bytes) }
                ?: throw IllegalStateException("写不回相册")

            val done = ContentValues().apply {
                put(MediaStore.Images.Media.IS_PENDING, 0)
            }
            host.contentResolver.update(uri, done, null, null)

            val thumbBitmap = runCatching {
                host.contentResolver.loadThumbnail(
                    uri, Size(Ui.dp(host, 54), Ui.dp(host, 54)), null
                )
            }.getOrNull()

            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
            val sizeText = if (bounds.outWidth > 0 && bounds.outHeight > 0) {
                " · ${bounds.outWidth}×${bounds.outHeight}"
            } else ""

            host.runOnUiThread {
                lastPhoto = uri
                thumbIcon.visibility = View.GONE
                if (thumbBitmap != null) thumb.setImageBitmap(thumbBitmap)
                else thumb.setImageURI(uri)
                Toast.makeText(host, "照片已保存到相册$sizeText", Toast.LENGTH_SHORT).show()
            }
        } catch (e: Exception) {
            runCatching { host.contentResolver.delete(uri, null, null) }
            host.runOnUiThread {
                Toast.makeText(
                    host,
                    "照片保存失败：${e.message ?: e.javaClass.simpleName}",
                    Toast.LENGTH_LONG
                ).show()
            }
        } finally {
            capturing = false
        }
    }

    /** 把手里的 JPEG 像素直接转正；只写 EXIF 的方案在部分相册里仍会横着显示。 */
    private fun uprightJpeg(src: ByteArray, fallbackOrientation: Int): ByteArray {
        var exif = ExifInterface.ORIENTATION_NORMAL
        runCatching {
            exif = ExifInterface(ByteArrayInputStream(src))
                .getAttributeInt(
                    ExifInterface.TAG_ORIENTATION,
                    ExifInterface.ORIENTATION_NORMAL
                )
        }

        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(src, 0, src.size, bounds)
        val sw = bounds.outWidth
        val sh = bounds.outHeight
        if (sw <= 0 || sh <= 0) return src

        var rotate = 0
        var flipH = false
        var flipV = false
        when (exif) {
            ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> flipH = true
            ExifInterface.ORIENTATION_ROTATE_180 -> rotate = 180
            ExifInterface.ORIENTATION_FLIP_VERTICAL -> flipV = true
            ExifInterface.ORIENTATION_TRANSPOSE -> { rotate = 90; flipH = true }
            ExifInterface.ORIENTATION_ROTATE_90 -> rotate = 90
            ExifInterface.ORIENTATION_TRANSVERSE -> { rotate = 270; flipH = true }
            ExifInterface.ORIENTATION_ROTATE_270 -> rotate = 270
        }

        // 相机没写 EXIF（或写成 NORMAL）时，用 CameraX 的 targetRotation 兜底。
        if (exif == ExifInterface.ORIENTATION_NORMAL &&
            fallbackOrientation % 180 != 0 && sw > sh
        ) {
            rotate = fallbackOrientation
        }
        // 少数机型已经转正、EXIF 却仍写着 90/270；尺寸已经是竖的就别再转。
        if ((rotate == 90 || rotate == 270) && sh > sw) rotate = 0
        if (rotate == 0 && !flipH && !flipV) return src

        val bmp = BitmapFactory.decodeByteArray(src, 0, src.size) ?: return src
        val matrix = Matrix()
        if (rotate != 0) matrix.postRotate(rotate.toFloat())
        if (flipH) matrix.postScale(-1f, 1f)
        if (flipV) matrix.postScale(1f, -1f)
        val out = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, matrix, true)
        val bos = ByteArrayOutputStream()
        out.compress(Bitmap.CompressFormat.JPEG, prefs.cameraPhotoQuality, bos)
        if (out !== bmp) out.recycle()
        bmp.recycle()
        return bos.toByteArray().takeIf { it.isNotEmpty() } ?: src
    }

    // ---------------------------------------------------------------- 相册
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
                    showThumb(uri)
                }
            }
        }
    }

    private fun showThumb(uri: Uri) {
        thumbIcon.visibility = View.GONE
        runCatching {
            thumb.setImageBitmap(
                host.contentResolver.loadThumbnail(
                    uri, Size(Ui.dp(host, 54), Ui.dp(host, 54)), null
                )
            )
        }.onFailure { thumb.setImageURI(uri) }
    }

    // ---------------------------------------------------------------- 小部件
    /** 底部圆形按钮：半透明玻璃底 + 极细白边，避免原生相机那种厚重黑圈。 */
    private fun circleButton(
        icon: String,
        size: Int,
        rotate: Float = 0f,
        onClick: () -> Unit,
    ): FrameLayout =
        FrameLayout(host).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(0x52000000)
                setStroke(Ui.dp(host, 1.0f), 0x38FFFFFF)
            }
            isClickable = true
            setOnClickListener { onClick() }
            val iv = IconView(host, icon, (size * 0.44f).toInt(), 0xF2FFFFFF.toInt(), 1.7f)
            iv.rotation = rotate
            addView(iv, FrameLayout.LayoutParams(
                Ui.dp(host, (size * 0.44f).toInt()), Ui.dp(host, (size * 0.44f).toInt())
            ).apply { gravity = Gravity.CENTER })
        }

    /** 原生相机那种双层快门：外圈描边、内圈实心，按下缩一下。 */
    private class ShutterView(ctx: android.content.Context, private val onTap: () -> Unit) : View(ctx) {
        private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = Color.WHITE
            strokeWidth = Ui.dp(ctx, 2.6f).toFloat()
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
            canvas.drawCircle(cx, cy, r - Ui.dp(context, 13f), fill)
        }
    }
}
