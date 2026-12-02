package com.yingchuang.cast

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.view.accessibility.AccessibilityEvent

/**
 * 反向控制：把 PC 发来的点击 / 滑动 / 返回键注入到本机。
 * 不读取任何屏幕文字，只做手势注入。
 */
class ControlAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: ControlAccessibilityService? = null
            private set
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onInterrupt() = Unit

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }

    fun tap(x: Float, y: Float) {
        val path = Path().apply { moveTo(x, y) }
        dispatch(path, 60)
    }

    /**
     * 按真实轨迹拖动：points 是 x0,y0,x1,y1… 的扁平数组。
     * 只走一条直线的话，进度条这种要「按住拖」的控件会明显不跟手。
     */
    fun swipe(points: FloatArray, duration: Long) {
        if (points.size < 4) return
        val path = Path().apply {
            moveTo(points[0], points[1])
            var i = 2
            while (i + 1 < points.size) {
                lineTo(points[i], points[i + 1])
                i += 2
            }
        }
        dispatch(path, duration.coerceIn(80, 1500))
    }

    fun global(action: Int) {
        performGlobalAction(action)
    }

    private fun dispatch(path: Path, duration: Long) {
        val stroke = GestureDescription.StrokeDescription(path, 0, duration)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        dispatchGesture(gesture, null, null)
    }
}
