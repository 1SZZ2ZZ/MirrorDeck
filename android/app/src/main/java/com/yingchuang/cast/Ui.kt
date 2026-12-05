package com.yingchuang.cast

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView

/**
 * 手机端的一套设计语言。
 *
 * 所有页面都从这里取颜色和小部件，避免各页各写一份间距、圆角，
 * 最后拼出一个"AI 模板"的样子。
 */
object Ui {
    const val BG = 0xFF0A0F14.toInt()
    const val SURFACE = 0xE6121A21.toInt()
    const val SURFACE_HI = 0xE61A232B.toInt()
    const val BORDER = 0x332C3D47.toInt()
    const val TEXT = 0xFFE6EDF2.toInt()
    const val TEXT2 = 0xFF93A4AE.toInt()
    const val TEXT3 = 0xFF5F707A.toInt()
    const val ACCENT = 0xFF5FC7D6.toInt()
    const val ACCENT_INK = 0xFF06171B.toInt()
    const val OK = 0xFF5FC7D6.toInt()
    const val WARN = 0xFF8FA3B0.toInt()
    const val ERR = 0xFFE0705F.toInt()

    fun dp(ctx: Context, v: Float): Int = (v * ctx.resources.displayMetrics.density).toInt()
    fun dp(ctx: Context, v: Int): Int = dp(ctx, v.toFloat())

    fun ink(ctx: Context, color: Int, radius: Float, stroke: Int = 0, strokeColor: Int = 0): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(ctx, radius).toFloat()
            if (stroke > 0) setStroke(dp(ctx, stroke), strokeColor)
        }

    /** 一张卡片：深色面 + 1dp 描边，是页面里所有信息块的容器。 */
    fun card(ctx: Context, padH: Int = 18, padV: Int = 16, radius: Float = 16f, fill: Int = SURFACE): LinearLayout =
        LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            background = ink(ctx, fill, radius, 1, BORDER)
            setPadding(dp(ctx, padH), dp(ctx, padV), dp(ctx, padH), dp(ctx, padV))
        }

    fun text(ctx: Context, s: String, size: Float, color: Int = TEXT, bold: Boolean = false): TextView =
        TextView(ctx).apply {
            text = s
            setTextColor(color)
            textSize = size
            includeFontPadding = false
            if (bold) setTypeface(typeface, Typeface.BOLD)
        }

    fun title(ctx: Context, s: String, size: Float = 17f): TextView = text(ctx, s, size, TEXT, true)

    fun caption(ctx: Context, s: String, size: Float = 12.5f, color: Int = TEXT3): TextView =
        text(ctx, s, size, color).apply { setLineSpacing(dp(ctx, 3).toFloat(), 1f) }

    fun divider(ctx: Context): View = View(ctx).apply {
        setBackgroundColor(0x1FFFFFFF)
    }

    /** 实心主按钮：整页通常只有一个，用来做「扫码连接」这类主要动作。 */
    fun primary(ctx: Context, s: String, height: Int = 48): TextView = text(ctx, s, 15f, ACCENT_INK, true).apply {
        gravity = Gravity.CENTER
        background = ink(ctx, ACCENT, 12f)
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(ctx, height))
        isClickable = true
        isFocusable = true
    }

    /** 次级按钮：描边、透明底，不跟主按钮抢注意力。 */
    fun ghost(ctx: Context, s: String, height: Int = 44): TextView = text(ctx, s, 14f, TEXT2).apply {
        gravity = Gravity.CENTER
        background = ink(ctx, 0x99171C24.toInt(), 12f, 1, BORDER)
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(ctx, height))
        isClickable = true
        isFocusable = true
    }

    fun full(lp: LinearLayout.LayoutParams.() -> Unit = {}): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply(lp)

    fun gap(ctx: Context, v: Int): View = View(ctx).apply {
        layoutParams = LinearLayout.LayoutParams(1, dp(ctx, v))
    }

    /** 小胶囊标签，例如「已连接」「局域网」。 */
    fun tag(ctx: Context, s: String, color: Int): TextView = text(ctx, s, 11f, color, true).apply {
        background = ink(ctx, (color and 0x00FFFFFF) or 0x1F000000, 20f)
        setPadding(dp(ctx, 9), dp(ctx, 4), dp(ctx, 9), dp(ctx, 4))
    }

    /** 设置页的一行：标题 + 说明 + 右侧控件。 */
    fun row(ctx: Context, title: String, sub: String?, trailing: View, padV: Int = 13): LinearLayout {
        val row = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(ctx, padV), 0, dp(ctx, padV))
        }
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        col.addView(text(ctx, title, 14.5f, TEXT))
        if (!sub.isNullOrEmpty()) {
            col.addView(caption(ctx, sub, 11.5f, TEXT3).apply {
                setPadding(0, dp(ctx, 4), 0, 0)
            })
        }
        row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(trailing)
        return row
    }

    /** 分段选择器：设置页里「1080p / 720p」这种二选一、三选一。 */
    class Segmented(ctx: Context, options: List<String>, initial: Int, private val onPick: (Int) -> Unit) :
        LinearLayout(ctx) {
        private val chips = ArrayList<TextView>()
        private var selected = initial

        init {
            orientation = HORIZONTAL
            background = ink(ctx, 0xE60E151B.toInt(), 11f)
            setPadding(dp(ctx, 3), dp(ctx, 3), dp(ctx, 3), dp(ctx, 3))
            options.forEachIndexed { i, label ->
                val tv = text(context, label, 12.5f, TEXT2).apply {
                    gravity = Gravity.CENTER
                    setPadding(dp(context, 10), dp(context, 8), dp(context, 10), dp(context, 8))
                    isClickable = true
                    setOnClickListener {
                        if (selected != i) {
                            selected = i
                            paint()
                            onPick(i)
                        }
                    }
                }
                chips.add(tv)
                addView(tv, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            }
            paint()
        }

        fun select(i: Int) {
            selected = i
            paint()
        }

        private fun paint() {
            chips.forEachIndexed { i, tv ->
                if (i == selected) {
                    tv.setTextColor(ACCENT_INK)
                    tv.background = ink(context, ACCENT, 9f)
                    tv.setTypeface(tv.typeface, Typeface.BOLD)
                } else {
                    tv.setTextColor(TEXT3)
                    tv.background = null
                    tv.setTypeface(tv.typeface, Typeface.NORMAL)
                }
            }
        }
    }
}

/** 线性图标：统一 24 的网格、2dp 线宽、圆头，跟页面里的字重配得上。 */
class IconView(
    ctx: Context,
    private var kind: String,
    sizeDp: Int,
    color: Int = Ui.TEXT2,
    strokeDp: Float = 1.7f,
) : View(ctx) {
    private val side = Ui.dp(ctx, sizeDp)

    /** 循环箭头是实心图形，和线性图标不是一套画法，单独用矢量资源并跟着颜色走。 */
    private val loopDrawable: android.graphics.drawable.Drawable? by lazy {
        androidx.core.content.ContextCompat.getDrawable(ctx, R.drawable.ic_loop)?.mutate()
    }

    /** 附近的电脑用的三段信号弧，同样是实心矢量。 */
    private val wifiArcDrawable: android.graphics.drawable.Drawable? by lazy {
        androidx.core.content.ContextCompat.getDrawable(ctx, R.drawable.ic_wifi_arc)?.mutate()
    }

    /** USB 三叉戟图标，实心矢量。 */
    private val usbTridentDrawable: android.graphics.drawable.Drawable? by lazy {
        androidx.core.content.ContextCompat.getDrawable(ctx, R.drawable.ic_usb_trident)?.mutate()
    }

    /** 相机页的前后摄切换图标：相机轮廓 + 双向循环箭头，实心矢量。 */
    private val flipCameraDrawable: android.graphics.drawable.Drawable? by lazy {
        androidx.core.content.ContextCompat.getDrawable(ctx, R.drawable.ic_flip_camera_alt)?.mutate()
    }

    private val p = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        // 画布按 24 网格缩放，线宽也必须是网格单位，否则图标会被画得又粗又糊
        strokeWidth = strokeDp
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        this.color = color
    }

    init {
        layoutParams = LinearLayout.LayoutParams(side, side)
    }

    /**
     * 固定成正方形。默认 View 在 AT_MOST 下会撑满父容器，
     * 放进 LinearLayout 时图标会被拉成整行宽，把底栏顶到全屏（v1.4.0 的 bug）。
     */
    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(side, side)
    }

    fun setColor(c: Int) {
        p.color = c
        invalidate()
    }

    /** 快捷按钮要在“断开 / 重连”之间切换图标，不能只换文字。 */
    fun setIcon(name: String) {
        if (name == kind) return
        kind = name
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val s = minOf(width, height).toFloat() / 24f
        canvas.save()
        canvas.scale(s, s)
        val path = Path()
        when (kind) {
            "home" -> {
                path.moveTo(3.6f, 10.4f); path.lineTo(12f, 3.6f); path.lineTo(20.4f, 10.4f)
                path.moveTo(5.6f, 9.6f); path.lineTo(5.6f, 20f); path.lineTo(18.4f, 20f); path.lineTo(18.4f, 9.6f)
                canvas.drawPath(path, p)
            }
            "files" -> {
                path.moveTo(3.4f, 7.2f); path.lineTo(3.4f, 19f); path.lineTo(20.6f, 19f); path.lineTo(20.6f, 7.2f)
                path.close()
                path.moveTo(3.4f, 7.2f); path.lineTo(9.4f, 7.2f); path.lineTo(11f, 5f); path.lineTo(15.4f, 5f)
                canvas.drawPath(path, p)
            }
            "settings" -> {
                canvas.drawCircle(12f, 12f, 3.2f, p)
                canvas.drawCircle(12f, 12f, 7.4f, p)
                for (i in 0 until 8) {
                    val a = (i * Math.PI / 4).toFloat()
                    val x1 = 12f + Math.cos(a.toDouble()).toFloat() * 7.6f
                    val y1 = 12f + Math.sin(a.toDouble()).toFloat() * 7.6f
                    val x2 = 12f + Math.cos(a.toDouble()).toFloat() * 9.6f
                    val y2 = 12f + Math.sin(a.toDouble()).toFloat() * 9.6f
                    canvas.drawLine(x1, y1, x2, y2, p)
                }
            }
            "user" -> {
                canvas.drawCircle(12f, 8.4f, 3.7f, p)
                path.moveTo(4.8f, 20f)
                path.cubicTo(5.6f, 15.6f, 8.4f, 13.8f, 12f, 13.8f)
                path.cubicTo(15.6f, 13.8f, 18.4f, 15.6f, 19.2f, 20f)
                canvas.drawPath(path, p)
            }
            "scan" -> {
                path.moveTo(3.6f, 8.4f); path.lineTo(3.6f, 4.4f); path.lineTo(7.6f, 4.4f)
                path.moveTo(16.4f, 4.4f); path.lineTo(20.4f, 4.4f); path.lineTo(20.4f, 8.4f)
                path.moveTo(20.4f, 15.6f); path.lineTo(20.4f, 19.6f); path.lineTo(16.4f, 19.6f)
                path.moveTo(7.6f, 19.6f); path.lineTo(3.6f, 19.6f); path.lineTo(3.6f, 15.6f)
                canvas.drawPath(path, p)
                canvas.drawLine(3.6f, 12f, 20.4f, 12f, p)
            }
            "camera" -> {
                val r = RectF(3.2f, 6.8f, 20.8f, 19.4f)
                canvas.drawRoundRect(r, 3f, 3f, p)
                canvas.drawCircle(12f, 13.2f, 3.4f, p)
                canvas.drawLine(8.6f, 6.8f, 9.8f, 4.6f, p)
                canvas.drawLine(9.8f, 4.6f, 14.2f, 4.6f, p)
                canvas.drawLine(14.2f, 4.6f, 15.4f, 6.8f, p)
            }
            "rotate" -> {
                val r = RectF(4.6f, 4.6f, 19.4f, 19.4f)
                canvas.drawArc(r, -60f, 250f, false, p)
                path.moveTo(15.4f, 3.4f); path.lineTo(19.4f, 5.2f); path.lineTo(16.6f, 8.6f)
                canvas.drawPath(path, p)
            }
            "pause" -> {
                canvas.drawLine(9f, 5.6f, 9f, 18.4f, p)
                canvas.drawLine(15f, 5.6f, 15f, 18.4f, p)
            }
            "play" -> {
                path.moveTo(8.2f, 5.2f); path.lineTo(19f, 12f); path.lineTo(8.2f, 18.8f)
                path.close()
                canvas.drawPath(path, p)
            }
            "stop" -> canvas.drawRoundRect(RectF(6.4f, 6.4f, 17.6f, 17.6f), 2.6f, 2.6f, p)
            "disconnect" -> {
                // 两节断开的链环：中间留缺口，比“方块停止”更像断开连接
                canvas.save()
                canvas.rotate(-40f, 12f, 12f)
                canvas.drawRoundRect(RectF(2.8f, 9.4f, 11.0f, 14.6f), 2.6f, 2.6f, p)
                canvas.drawRoundRect(RectF(13.0f, 9.4f, 21.2f, 14.6f), 2.6f, 2.6f, p)
                canvas.restore()
            }
            "reconnect" -> {
                // 上下两段圆弧 + 箭头，表示重新接上，不再用链条图标
                val r = RectF(4.8f, 4.8f, 19.2f, 19.2f)
                canvas.drawArc(r, 205f, 115f, false, p)
                canvas.drawArc(r, 25f, 115f, false, p)
                path.moveTo(15.2f, 5.0f); path.lineTo(18.1f, 6.8f); path.lineTo(16.4f, 9.7f)
                path.moveTo(8.8f, 19.0f); path.lineTo(5.9f, 17.2f); path.lineTo(7.6f, 14.3f)
                canvas.drawPath(path, p)
            }
            "plus" -> {
                canvas.drawLine(12f, 5.6f, 12f, 18.4f, p)
                canvas.drawLine(5.6f, 12f, 18.4f, 12f, p)
            }
            "refresh" -> {
                canvas.drawArc(RectF(4.8f, 4.8f, 19.2f, 19.2f), 40f, -290f, false, p)
                path.moveTo(18.6f, 4.2f); path.lineTo(19.6f, 9.2f); path.lineTo(14.6f, 8.6f)
                canvas.drawPath(path, p)
            }
            "loop" -> {
                loopDrawable?.let { d ->
                    d.setTint(p.color)
                    d.setBounds(0, 0, 24, 24)
                    d.draw(canvas)
                }
            }
            "wifi-arc" -> {
                wifiArcDrawable?.let { d ->
                    d.setTint(p.color)
                    d.setBounds(0, 0, 24, 24)
                    d.draw(canvas)
                }
            }
            "usb-trident" -> {
                usbTridentDrawable?.let { d ->
                    d.setTint(p.color)
                    d.setBounds(0, 0, 24, 24)
                    d.draw(canvas)
                }
            }
            "chevron" -> {
                path.moveTo(9.4f, 6.2f); path.lineTo(15.2f, 12f); path.lineTo(9.4f, 17.8f)
                canvas.drawPath(path, p)
            }
            "folder" -> {
                path.moveTo(3.4f, 7f); path.lineTo(3.4f, 18.6f); path.lineTo(20.6f, 18.6f); path.lineTo(20.6f, 7f); path.close()
                path.moveTo(3.4f, 7f); path.lineTo(10f, 7f); path.lineTo(11.6f, 4.8f); path.lineTo(16f, 4.8f)
                canvas.drawPath(path, p)
            }
            "flip-camera" -> {
                canvas.drawRoundRect(RectF(3.4f, 8.2f, 20.6f, 19.8f), 3f, 3f, p)
                path.moveTo(8.8f, 8.2f); path.lineTo(9.8f, 6.4f)
                path.lineTo(14.2f, 6.4f); path.lineTo(15.2f, 8.2f)
                canvas.drawPath(path, p)
                val lens = RectF(8.4f, 11.4f, 15.6f, 18.6f)
                canvas.drawArc(lens, 200f, 130f, false, p)
                path.moveTo(14.4f, 11.4f); path.lineTo(16f, 11.8f); path.lineTo(15.3f, 13.4f)
                canvas.drawPath(path, p)
                canvas.drawArc(lens, 20f, 130f, false, p)
                path.moveTo(9.6f, 18.6f); path.lineTo(8f, 18.2f); path.lineTo(8.7f, 16.6f)
                canvas.drawPath(path, p)
            }
            "flip-camera-alt" -> {
                flipCameraDrawable?.let { d ->
                    d.setTint(p.color)
                    d.setBounds(0, 0, 24, 24)
                    d.draw(canvas)
                }
            }
            "image" -> {
                canvas.drawRoundRect(RectF(3.4f, 4.8f, 20.6f, 19.2f), 3f, 3f, p)
                canvas.drawCircle(8.6f, 9.6f, 1.7f, p)
                path.moveTo(4.6f, 17.4f); path.lineTo(9.6f, 12.4f); path.lineTo(13.2f, 16f)
                path.lineTo(15.8f, 13.4f); path.lineTo(19.4f, 17f)
                canvas.drawPath(path, p)
            }
            "monitor" -> {
                canvas.drawRoundRect(RectF(2.8f, 4.4f, 21.2f, 16.4f), 2.2f, 2.2f, p)
                canvas.drawLine(12f, 16.4f, 12f, 19.6f, p)
                canvas.drawLine(8f, 19.6f, 16f, 19.6f, p)
            }
            "edit" -> {
                path.moveTo(5f, 19f); path.lineTo(6.2f, 14.4f); path.lineTo(15.8f, 4.8f)
                path.lineTo(19.2f, 8.2f); path.lineTo(9.6f, 17.8f); path.close()
                canvas.drawPath(path, p)
            }
            "trash" -> {
                canvas.drawLine(4.6f, 6.8f, 19.4f, 6.8f, p)
                path.moveTo(6.6f, 6.8f); path.lineTo(7.8f, 19.8f); path.lineTo(16.2f, 19.8f); path.lineTo(17.4f, 6.8f)
                canvas.drawPath(path, p)
                canvas.drawLine(9.4f, 4.2f, 14.6f, 4.2f, p)
            }
            "help" -> {
                canvas.drawCircle(12f, 12f, 8.6f, p)
                path.moveTo(9.2f, 9.4f)
                path.cubicTo(9.2f, 6.8f, 14.8f, 6.8f, 14.8f, 9.8f)
                path.cubicTo(14.8f, 12f, 12f, 12f, 12f, 14.4f)
                canvas.drawPath(path, p)
                canvas.drawCircle(12f, 17.4f, 0.9f, p)
            }
            "info" -> {
                canvas.drawCircle(12f, 12f, 8.6f, p)
                canvas.drawLine(12f, 10.8f, 12f, 16.6f, p)
                canvas.drawCircle(12f, 7.6f, 0.9f, p)
            }
            "wifi" -> {
                canvas.drawArc(RectF(3.2f, 4.4f, 20.8f, 18.4f), 200f, 140f, false, p)
                canvas.drawArc(RectF(6.6f, 8.4f, 17.4f, 18.4f), 205f, 130f, false, p)
                canvas.drawCircle(12f, 17.6f, 1.1f, p)
            }
            "usb" -> {
                canvas.drawLine(12f, 3.2f, 12f, 20.8f, p)
                path.moveTo(12f, 12f); path.lineTo(17.4f, 7.6f); path.lineTo(17.4f, 5.4f)
                canvas.drawPath(path, p)
                path.moveTo(12f, 15.2f); path.lineTo(7f, 11f); path.lineTo(7f, 8.8f)
                canvas.drawPath(path, p)
                canvas.drawCircle(12f, 20.8f, 1.1f, p)
            }
            "check" -> {
                path.moveTo(5f, 12.6f); path.lineTo(10f, 17.4f); path.lineTo(19.2f, 6.8f)
                canvas.drawPath(path, p)
            }
            "eye" -> {
                path.moveTo(2.8f, 12f)
                path.cubicTo(6f, 6.6f, 18f, 6.6f, 21.2f, 12f)
                path.cubicTo(18f, 17.4f, 6f, 17.4f, 2.8f, 12f)
                canvas.drawPath(path, p)
                canvas.drawCircle(12f, 12f, 2.9f, p)
            }
            "eye-off" -> {
                path.moveTo(2.8f, 12f)
                path.cubicTo(6f, 6.6f, 18f, 6.6f, 21.2f, 12f)
                path.cubicTo(18f, 17.4f, 6f, 17.4f, 2.8f, 12f)
                canvas.drawPath(path, p)
                canvas.drawLine(4.4f, 19.4f, 19.6f, 4.6f, p)
            }
            "more" -> {
                canvas.drawCircle(6f, 12f, 1.2f, p)
                canvas.drawCircle(12f, 12f, 1.2f, p)
                canvas.drawCircle(18f, 12f, 1.2f, p)
            }
            "link" -> {
                canvas.drawArc(RectF(2.6f, 8.4f, 12.6f, 15.6f), 80f, 200f, false, p)
                canvas.drawArc(RectF(11.4f, 8.4f, 21.4f, 15.6f), -100f, 200f, false, p)
            }
            "upload" -> {
                canvas.drawLine(12f, 16.6f, 12f, 4.6f, p)
                path.moveTo(7.4f, 9f); path.lineTo(12f, 4.4f); path.lineTo(16.6f, 9f)
                canvas.drawPath(path, p)
                path.moveTo(4.6f, 15.4f); path.lineTo(4.6f, 19.6f); path.lineTo(19.4f, 19.6f); path.lineTo(19.4f, 15.4f)
                canvas.drawPath(path, p)
            }
            "send" -> {
                path.moveTo(3.6f, 12f); path.lineTo(20.4f, 4.4f); path.lineTo(15.4f, 20.2f)
                path.lineTo(11.8f, 13.4f); path.close()
                canvas.drawPath(path, p)
            }
            else -> canvas.drawCircle(12f, 12f, 8f, p)
        }
        canvas.restore()
    }
}
