package com.yingchuang.cast

import android.app.Service
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * 投屏中的手机端悬浮控件。
 *
 * 展开是一排图标（横竖屏 / 截图 / 暂停 / 收起 / 结束），
 * 收起是一颗半透明小球，藏在屏幕边上不挡字幕；点一下再展开。
 */
class FloatService : Service() {

    companion object {
        @Volatile
        private var running = false

        fun show(ctx: Context) {
            if (!Settings.canDrawOverlays(ctx)) return
            if (running) return
            runCatching { ctx.startService(Intent(ctx, FloatService::class.java)) }
        }

        fun hide(ctx: Context) {
            runCatching { ctx.stopService(Intent(ctx, FloatService::class.java)) }
        }
    }

    private lateinit var wm: WindowManager
    private var bar: View? = null
    private var ball: View? = null
    private var params: WindowManager.LayoutParams? = null
    private var collapsed = false
    private lateinit var pauseIcon: IconView
    private val handler = Handler(Looper.getMainLooper())

    private val ticker = object : Runnable {
        override fun run() {
            if (!running) return
            val paused = CastState.paused
            pauseIcon.setColor(if (paused) Ui.ACCENT else Ui.TEXT2)
            handler.postDelayed(this, 700)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        running = true
        wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        buildBar()
        buildBall()
        showBar()
        handler.post(ticker)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        running = false
        handler.removeCallbacksAndMessages(null)
        runCatching { bar?.let { wm.removeView(it) } }
        runCatching { ball?.let { wm.removeView(it) } }
        bar = null
        ball = null
        super.onDestroy()
    }

    // ------------------------------------------------------------------ 展开条
    private fun buildBar() {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Ui.ink(this@FloatService, 0xF21B212A.toInt(), 23f, 1, 0xFF39434F.toInt())
            setPadding(Ui.dp(this@FloatService, 6), Ui.dp(this@FloatService, 5), Ui.dp(this@FloatService, 6), Ui.dp(this@FloatService, 5))
        }
        row.addView(toolButton("loop") { MainActivity.current?.switchToLandscape() })
        row.addView(toolButton("camera") { shot() })
        pauseIcon = IconView(this, "pause", 21, Ui.TEXT2)
        row.addView(wrap(pauseIcon) { togglePause() })
        row.addView(separator())
        row.addView(toolButton("eye-off") { collapse() })
        row.addView(separator())
        row.addView(toolButton("stop", Ui.ERR) { finishCast() })
        bar = row
    }

    private fun separator(): View = View(this).apply {
        setBackgroundColor(0x26FFFFFF)
        layoutParams = LinearLayout.LayoutParams(Ui.dp(this@FloatService, 1), Ui.dp(this@FloatService, 22))
            .apply { leftMargin = Ui.dp(this@FloatService, 4); rightMargin = Ui.dp(this@FloatService, 4) }
    }

    private fun toolButton(icon: String, color: Int = Ui.TEXT2, onClick: () -> Unit): FrameLayout =
        wrap(IconView(this, icon, 21, color), onClick)

    private fun wrap(icon: IconView, onClick: () -> Unit): FrameLayout {
        val size = Ui.dp(this, 38)
        val box = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(size, size)
            isClickable = true
            setOnClickListener { onClick() }
        }
        box.addView(icon, FrameLayout.LayoutParams(
            Ui.dp(this, 21), Ui.dp(this, 21), Gravity.CENTER
        ))
        return box
    }

    // ------------------------------------------------------------------ 收起球
    private fun buildBall() {
        val box = FrameLayout(this).apply {
            background = Ui.ink(this@FloatService, 0xD91B212A.toInt(), 22f, 1, 0xFF39434F.toInt())
            isClickable = true
            setOnClickListener { expand() }
        }
        box.addView(TextView(this).apply {
            text = "映"
            setTextColor(Ui.ACCENT)
            textSize = 14f
            gravity = Gravity.CENTER
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ))
        ball = box
    }

    private fun showBar() {
        collapsed = false
        val p = params ?: baseParams().also { params = it }
        p.width = WindowManager.LayoutParams.WRAP_CONTENT
        p.height = WindowManager.LayoutParams.WRAP_CONTENT
        runCatching { ball?.let { if (it.parent != null) wm.removeView(it) } }
        val v = bar ?: return
        if (v.parent != null) wm.removeView(v)
        runCatching { wm.addView(v, p) }
        attachDrag(v)
    }

    private fun showBall() {
        collapsed = true
        val p = params ?: baseParams().also { params = it }
        p.width = Ui.dp(this, 44)
        p.height = Ui.dp(this, 44)
        runCatching { bar?.let { if (it.parent != null) wm.removeView(it) } }
        val v = ball ?: return
        if (v.parent != null) wm.removeView(v)
        runCatching { wm.addView(v, p) }
        attachDrag(v)
    }

    private fun collapse() = showBall()

    private fun expand() = showBar()

    private fun baseParams(): WindowManager.LayoutParams =
        WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            android.graphics.PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = dp(16)
            y = dp(120)
        }

    /** 按住能拖，松手吸到左右边；没怎么动就当成点击。 */
    private fun attachDrag(v: View) {
        var downX = 0f
        var downY = 0f
        var startX = 0
        var startY = 0
        var dragged = false
        v.setOnTouchListener { _, e ->
            val p = params ?: return@setOnTouchListener false
            when (e.action) {
                MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX
                    downY = e.rawY
                    startX = p.x
                    startY = p.y
                    dragged = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = e.rawX - downX
                    val dy = e.rawY - downY
                    if (Math.abs(dx) > dp(6) || Math.abs(dy) > dp(6)) dragged = true
                    if (dragged) {
                        p.x = (startX + dx).toInt()
                        p.y = (startY + dy).toInt().coerceAtLeast(0)
                        runCatching { wm.updateViewLayout(v, p) }
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (dragged) {
                        // 吸边：留 12dp 边距，别贴死
                        val screenW = resources.displayMetrics.widthPixels
                        val w = v.width.takeIf { it > 0 } ?: dp(120)
                        val center = p.x + w / 2
                        p.x = if (center < screenW / 2) dp(6) else screenW - w - dp(6)
                        runCatching { wm.updateViewLayout(v, p) }
                    } else {
                        if (collapsed) expand() else v.performClick()
                    }
                    true
                }
                else -> false
            }
        }
    }

    // ------------------------------------------------------------------ 动作
    private fun shot() {
        val svc = CastService.instance
        if (svc == null) return
        svc.captureScreenshot { ok, msg ->
            handler.post { toast(msg) }
        }
    }

    private fun togglePause() {
        val svc = CastService.instance ?: return
        val paused = svc.togglePaused()
        pauseIcon.setColor(if (paused) Ui.ACCENT else Ui.TEXT2)
        toast(if (paused) "已暂停，点一下继续" else "继续投屏")
    }

    private fun finishCast() {
        MainActivity.current?.stopCast()
            ?: runCatching {
                startService(Intent(this, CastService::class.java).setAction(CastService.ACTION_STOP))
            }
        stopSelf()
    }

    private fun toast(text: String) {
        android.widget.Toast.makeText(this, text, android.widget.Toast.LENGTH_SHORT).show()
    }

    private fun dp(v: Int): Int = Ui.dp(this, v)
}
