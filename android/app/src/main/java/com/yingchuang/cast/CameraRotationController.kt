package com.yingchuang.cast

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.hardware.display.DisplayManager
import android.os.Handler
import android.os.Looper
import android.view.Display
import android.view.OrientationEventListener
import android.view.Surface
import android.view.View
import android.view.WindowManager
import androidx.camera.core.ImageCapture
import androidx.camera.core.Preview
import androidx.camera.view.PreviewView
import kotlin.math.abs

/**
 * 让 Preview 和 ImageCapture 始终使用同一个屏幕旋转。
 *
 * 正常情况以 PreviewView 当前所在屏幕的 rotation 为准；屏幕旋转暂时拿不到时
 * 才用 OrientationEventListener 兜底。手机平放时重力 Z 轴接近 ±9.8，方向传感器
 * 不可靠，直接跳过，保留最后一次稳定方向。
 */
class CameraRotationController(
    private val context: Context,
    private val previewView: PreviewView,
) : DisplayManager.DisplayListener, SensorEventListener {

    private companion object {
        const val ROTATION_UNKNOWN = -1
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private val displayManager = context.getSystemService(DisplayManager::class.java)
    private val sensorManager = context.getSystemService(SensorManager::class.java)

    private val gravitySensor: Sensor? = sensorManager?.let {
        it.getDefaultSensor(Sensor.TYPE_GRAVITY)
            ?: it.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    }

    private var preview: Preview? = null
    private var imageCapture: ImageCapture? = null
    private var started = false

    private var lastApplied = Surface.ROTATION_0
    private var sensorOrientation = -1
    private var isFlat = false

    private val gravity = FloatArray(3)
    private var hasGravity = false

    private var pendingRotation = ROTATION_UNKNOWN
    private var pendingCount = 0

    private val orientationListener = object : OrientationEventListener(
        context,
        SensorManager.SENSOR_DELAY_NORMAL
    ) {
        override fun onOrientationChanged(orientation: Int) {
            if (orientation == ORIENTATION_UNKNOWN) return
            sensorOrientation = orientation

            // 平放时方向传感器不可靠，不用它改旋转。
            if (isFlat) return

            // 只有屏幕旋转暂时不可用时才使用传感器兜底。
            if (currentDisplayRotation() == ROTATION_UNKNOWN) {
                applyIfStable(sensorRotation(orientation))
            }
        }
    }

    private val layoutListener = View.OnLayoutChangeListener {
            _, _, _, _, _, _, _, _, _ -> sync()
    }

    fun bind(preview: Preview, imageCapture: ImageCapture) {
        this.preview = preview
        this.imageCapture = imageCapture
        sync()
    }

    fun start() {
        if (started) return
        started = true

        displayManager?.registerDisplayListener(this, mainHandler)
        gravitySensor?.let {
            sensorManager?.registerListener(
                this,
                it,
                SensorManager.SENSOR_DELAY_NORMAL,
                mainHandler
            )
        }
        runCatching { orientationListener.enable() }
        previewView.addOnLayoutChangeListener(layoutListener)
        sync()
    }

    fun stop() {
        if (!started) return
        started = false

        displayManager?.unregisterDisplayListener(this)
        sensorManager?.unregisterListener(this)
        orientationListener.disable()
        previewView.removeOnLayoutChangeListener(layoutListener)

        preview = null
        imageCapture = null
    }

    // ------------------------------------------------------------ 屏幕旋转

    override fun onDisplayChanged(displayId: Int) {
        if (displayId == Display.DEFAULT_DISPLAY) sync()
    }

    override fun onDisplayAdded(displayId: Int) = Unit
    override fun onDisplayRemoved(displayId: Int) = Unit

    private fun sync() {
        val rotation = currentDisplayRotation()
        if (rotation == ROTATION_UNKNOWN) {
            if (!isFlat && sensorOrientation >= 0) {
                applyIfStable(sensorRotation(sensorOrientation))
            }
            return
        }
        apply(rotation)
    }

    private fun currentDisplayRotation(): Int {
        val display = if (previewView.isAttachedToWindow) previewView.display else null

        @Suppress("DEPRECATION")
        val fallback = context
            .getSystemService(WindowManager::class.java)
            ?.defaultDisplay

        return (display ?: fallback)?.rotation ?: ROTATION_UNKNOWN
    }

    private fun apply(rotation: Int) {
        if (rotation != Surface.ROTATION_0 &&
            rotation != Surface.ROTATION_90 &&
            rotation != Surface.ROTATION_180 &&
            rotation != Surface.ROTATION_270
        ) {
            return
        }

        lastApplied = rotation
        preview?.targetRotation = rotation
        imageCapture?.targetRotation = rotation
    }

    private fun applyIfStable(rotation: Int) {
        if (rotation == lastApplied) {
            pendingRotation = ROTATION_UNKNOWN
            pendingCount = 0
            return
        }

        if (rotation == pendingRotation) {
            pendingCount++
        } else {
            pendingRotation = rotation
            pendingCount = 1
        }

        if (pendingCount >= 3) {
            apply(rotation)
            pendingRotation = ROTATION_UNKNOWN
            pendingCount = 0
        }
    }

    /**
     * OrientationEventListener 的角度换算成 Display 旋转。
     * 90° 对应 ROTATION_270，是因为 Display 旋转方向和传感器角度方向相反。
     */
    private fun sensorRotation(orientation: Int): Int = when (orientation) {
        in 45..134 -> Surface.ROTATION_270
        in 135..224 -> Surface.ROTATION_180
        in 225..314 -> Surface.ROTATION_90
        else -> Surface.ROTATION_0
    }

    // ------------------------------------------------------------ 平放判断

    override fun onSensorChanged(event: SensorEvent) {
        if (event.sensor.type != Sensor.TYPE_GRAVITY &&
            event.sensor.type != Sensor.TYPE_ACCELEROMETER
        ) {
            return
        }

        val alpha = if (hasGravity) 0.8f else 1f
        for (i in 0..2) {
            gravity[i] = alpha * gravity[i] + (1f - alpha) * event.values[i]
        }
        hasGravity = true

        // 手机平放时 Z 轴约等于 ±9.8；超过 8.0 就认为方向不可靠。
        val flatNow = abs(gravity[2]) > 8.0f
        if (flatNow != isFlat) {
            isFlat = flatNow
            // 从平放恢复时重新同步；平放期间保持最后一次稳定方向。
            if (!isFlat) sync()
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
}

