package com.yingchuang.cast

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.util.AttributeSet
import android.view.View
import android.view.animation.LinearInterpolator

/**
 * 扫一扫取景层：暗色遮罩 + 四角括号 + 扫描线 + 提示语。
 * 相机预览在下面一层，这里只画"玻璃"。
 */
class ScanOverlayView @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null, defStyle: Int = 0
) : View(context, attrs, defStyle) {

    companion object {
        private const val SIDE_RATIO = 0.74f     // 取景框边长占屏宽
        private const val MAX_SIDE_RATIO = 0.52f // 不超过屏高的一半
        private const val CENTER_RATIO = 0.44f   // 取景框中心略高于视觉中心
        private const val ACCENT = 0xFF5FC7D6.toInt()

        /** 取景框位置，供 Activity 摆放提示语。 */
        fun frameRect(w: Int, h: Int): RectF {
            val side = minOf(w * SIDE_RATIO, h * MAX_SIDE_RATIO)
            val left = (w - side) / 2f
            val top = h * CENTER_RATIO - side / 2f
            return RectF(left, top, left + side, top + side)
        }
    }

    private val maskPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xA6000000.toInt() }
    private val cornerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        style = Paint.Style.STROKE
        strokeWidth = dp(3.4f)
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0x14FFFFFF
        style = Paint.Style.STROKE
        strokeWidth = dp(1f)
    }
    private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { strokeWidth = dp(2.2f) }
    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { strokeWidth = dp(9f) }
    private val hintPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFD9DEE8.toInt()
        textSize = dp(13.2f)
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.NORMAL)
    }

    private var animator: ValueAnimator? = null
    private var progress = 0f
    private val frame = RectF()
    private val cornerPath = Path()
    private var hint = context.getString(R.string.scan_hint)

    init {
        setLayerType(LAYER_TYPE_HARDWARE, null)
        startAnimator()
    }

    fun setHint(text: String) {
        hint = text
        invalidate()
    }

    fun pause() {
        animator?.pause()
    }

    fun resume() {
        animator?.resume()
    }

    private fun startAnimator() {
        animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 2300
            interpolator = LinearInterpolator()
            repeatCount = ValueAnimator.INFINITE
            addUpdateListener {
                progress = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        val r = frameRect(w, h)
        frame.set(r)
        val radius = dp(14f)
        cornerPath.reset()
        cornerPath.addRoundRect(frame, radius, radius, Path.Direction.CW)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()

        // 取景框外压暗
        canvas.drawRect(0f, 0f, w, frame.top, maskPaint)
        canvas.drawRect(0f, frame.bottom, w, h, maskPaint)
        canvas.drawRect(0f, frame.top, frame.left, frame.bottom, maskPaint)
        canvas.drawRect(frame.right, frame.top, w, frame.bottom, maskPaint)

        // 括号内极淡的边线，让框更"立"一点
        canvas.drawRoundRect(frame, dp(14f), dp(14f), ringPaint)
        drawCorners(canvas)

        // 扫描线
        val lineTop = frame.top + (frame.height() - dp(4f)) * progress
        val half = frame.width() / 2f
        val cx = frame.centerX()
        linePaint.shader = LinearGradient(
            cx - half, 0f, cx + half, 0f,
            intArrayOf(0x005FC7D6, ACCENT, ACCENT, 0x005FC7D6),
            floatArrayOf(0f, 0.18f, 0.82f, 1f),
            Shader.TileMode.CLAMP
        )
        glowPaint.shader = LinearGradient(
            cx - half, 0f, cx + half, 0f,
            intArrayOf(0x005FC7D6, 0x405FC7D6, 0x405FC7D6, 0x005FC7D6),
            floatArrayOf(0f, 0.18f, 0.82f, 1f),
            Shader.TileMode.CLAMP
        )
        canvas.drawLine(frame.left + dp(1f), lineTop, frame.right - dp(1f), lineTop, glowPaint)
        canvas.drawLine(frame.left + dp(1f), lineTop, frame.right - dp(1f), lineTop, linePaint)

        // 提示语，贴在取景框下方
        canvas.drawText(hint, frame.centerX(), frame.bottom + dp(30f), hintPaint)
    }

    private fun drawCorners(canvas: Canvas) {
        val len = dp(26f)
        val r = dp(16f)
        val x0 = frame.left
        val y0 = frame.top
        val x1 = frame.right
        val y1 = frame.bottom

        val p = Path()
        // 左上
        p.moveTo(x0, y0 + len); p.lineTo(x0, y0 + r); p.quadTo(x0, y0, x0 + r, y0); p.lineTo(x0 + len, y0)
        // 右上
        p.moveTo(x1 - len, y0); p.lineTo(x1 - r, y0); p.quadTo(x1, y0, x1, y0 + r); p.lineTo(x1, y0 + len)
        // 右下
        p.moveTo(x1, y1 - len); p.lineTo(x1, y1 - r); p.quadTo(x1, y1, x1 - r, y1); p.lineTo(x1 - len, y1)
        // 左下
        p.moveTo(x0 + len, y1); p.lineTo(x0 + r, y1); p.quadTo(x0, y1, x0, y1 - r); p.lineTo(x0, y1 - len)
        canvas.drawPath(p, cornerPaint)
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        animator = null
        super.onDetachedFromWindow()
    }

    private fun dp(v: Float): Float = v * resources.displayMetrics.density
}
