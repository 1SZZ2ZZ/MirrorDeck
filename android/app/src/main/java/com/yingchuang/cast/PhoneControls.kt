package com.yingchuang.cast

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.provider.Settings
import android.view.inputmethod.InputMethodManager
import android.widget.Toast
import org.json.JSONObject

/**
 * 手机控制的实际执行端：手电筒、勿扰、响铃、跳系统设置、打状态。
 * 全部走伴侣通道（CastService 的 phone 消息），不依赖 ADB。
 */
object PhoneControls {

    const val REQ_CAMERA = 4101

    private val main = Handler(Looper.getMainLooper())
    private var ringtone: Ringtone? = null
    private var ringStop: Runnable? = null

    // ---------------------------------------------------------------- 状态
    fun status(ctx: Context): JSONObject {
        val state = JSONObject()
        state.put("torch", torchOn(ctx))
        state.put("dnd", dndOn(ctx))
        state.put("wifi", wifiOn(ctx))
        state.put("bt", btOn(ctx))
        state.put("location", locationOn(ctx))
        val need = JSONObject()
        if (!hasCamera(ctx)) need.put("camera", true)
        if (!hasDndAccess(ctx)) need.put("dnd", true)
        if (!hasNotifAccess(ctx)) need.put("notif", true)
        return JSONObject().put("ok", true).put("state", state).put("need", need)
    }

    // ---------------------------------------------------------------- 手电筒
    fun torch(ctx: Context, on: Boolean): JSONObject {
        if (!hasCamera(ctx)) {
            PermissionActivity.requestCamera(ctx)
            return JSONObject().put("ok", false).put("need", "camera")
                .put("msg", "手机上已弹出相机授权，点「允许」后再按一次手电筒")
        }
        return try {
            val cm = ctx.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val id = cm.cameraIdList.firstOrNull { cam ->
                cm.getCameraCharacteristics(cam)
                    .get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            } ?: return JSONObject().put("ok", false).put("msg", "这台手机没有闪光灯")
            cm.setTorchMode(id, on)
            JSONObject().put("ok", true).put("state", JSONObject().put("torch", on))
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("msg", "手电筒打不开：${e.message ?: "被系统占用"}")
        }
    }

    private fun torchOn(ctx: Context): Boolean = false // 系统不提供读取开关的接口，前端只按最后一次操作显示

    // ---------------------------------------------------------------- 勿扰
    fun setDnd(ctx: Context, on: Boolean): JSONObject {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (!hasDndAccess(ctx)) {
            openPanel(ctx, "dnd")
            return JSONObject().put("ok", false).put("need", "dnd")
                .put("msg", "已打开手机上的「勿扰权限」设置，允许 MirrorDeck 后即可开关")
        }
        nm.setInterruptionFilter(
            if (on) NotificationManager.INTERRUPTION_FILTER_PRIORITY
            else NotificationManager.INTERRUPTION_FILTER_ALL
        )
        return JSONObject().put("ok", true).put("state", JSONObject().put("dnd", on))
    }

    private fun dndOn(ctx: Context): Boolean = runCatching {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.currentInterruptionFilter != NotificationManager.INTERRUPTION_FILTER_ALL
    }.getOrDefault(false)

    private fun hasDndAccess(ctx: Context): Boolean = runCatching {
        (ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .isNotificationPolicyAccessGranted
    }.getOrDefault(false)

    // ---------------------------------------------------------------- 响铃
    fun ring(ctx: Context, on: Boolean) {
        if (!on) {
            stopRing()
            return
        }
        stopRing()
        runCatching {
            val am = ctx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            am.setStreamVolume(AudioManager.STREAM_ALARM, am.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0)
            val uri: Uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
                ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
            val rt = RingtoneManager.getRingtone(ctx, uri)
            rt.audioAttributes = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()
            rt.play()
            ringtone = rt
            runCatching {
                val vib = ctx.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
                if (Build.VERSION.SDK_INT >= 26) {
                    vib.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 600, 400), 0))
                } else {
                    @Suppress("DEPRECATION") vib.vibrate(longArrayOf(0, 600, 400), 0)
                }
            }
            val stop = Runnable { stopRing() }
            ringStop = stop
            main.postDelayed(stop, 30_000)
            Toast.makeText(ctx, "正在响铃，再点一次「查找手机」停止", Toast.LENGTH_SHORT).show()
        }.onFailure {
            Toast.makeText(ctx, "响铃失败：${it.message ?: "系统限制"}", Toast.LENGTH_SHORT).show()
        }
    }

    fun stopRing() {
        ringStop?.let { main.removeCallbacks(it) }
        ringStop = null
        runCatching { ringtone?.stop() }
        ringtone = null
    }

    // ---------------------------------------------------------------- 系统设置
    private const val CH_PANEL = "yingchuang_panel2"
    private var panelSeq = 4000

    private fun panelName(panel: String): String = when (panel) {
        "wifi" -> "Wi-Fi"
        "internet" -> "网络"
        "bt" -> "蓝牙"
        "hotspot" -> "热点"
        "location" -> "定位"
        "dnd" -> "勿扰权限"
        "notif" -> "通知使用权"
        "accessibility" -> "无障碍"
        else -> "系统设置"
    }

    /**
     * 后台待命时系统不允许直接起 Activity，这里改成一条通知：
     * 用户点一下就等于他自己打开，所有 ROM 都不会拦。
     */
    private fun pushPanelEntry(ctx: Context, intent: Intent, panel: String): Boolean {
        val mgr = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        // 通知权限都被关了，这条兜底也就没意义，交回上层报"打不开"
        if (!mgr.areNotificationsEnabled()) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            mgr.createNotificationChannel(
                NotificationChannel(CH_PANEL, "后台设置入口", NotificationManager.IMPORTANCE_HIGH)
                    .apply {
                        description = "电脑端让你打开手机设置时在这里提醒"
                        lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                    }
            )
        }
        val open = PendingIntent.getActivity(
            ctx,
            panelSeq++,
            intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val n = Notification.Builder(ctx, CH_PANEL)
            .setContentTitle("MirrorDeck · 电脑请求打开${panelName(panel)}")
            .setContentText("点这条通知打开手机上的${panelName(panel)}设置")
            .setSmallIcon(android.R.drawable.ic_menu_manage)
            .setPriority(Notification.PRIORITY_HIGH)
            .setCategory(Notification.CATEGORY_RECOMMENDATION)
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        return runCatching {
            // 固定 id：连着点几个开关只保留最新一条入口，不刷屏
            mgr.notify(4100, n)
            true
        }.getOrDefault(false)
    }

    fun openPanel(ctx: Context, panel: String): Boolean {
        val intent = when (panel) {
            "wifi" -> if (Build.VERSION.SDK_INT >= 29) Intent(Settings.Panel.ACTION_WIFI)
            else Intent(Settings.ACTION_WIFI_SETTINGS)
            "internet" -> if (Build.VERSION.SDK_INT >= 29)
                Intent(Settings.Panel.ACTION_INTERNET_CONNECTIVITY)
            else Intent(Settings.ACTION_WIRELESS_SETTINGS)
            "bt" -> Intent(Settings.ACTION_BLUETOOTH_SETTINGS)
            "hotspot" -> if (Build.VERSION.SDK_INT >= 29)
                Intent(Settings.Panel.ACTION_INTERNET_CONNECTIVITY)
            else Intent(Settings.ACTION_WIRELESS_SETTINGS)
            "location" -> Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)
            "dnd" -> Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS)
            "notif" -> Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            "accessibility" -> Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
            "ime" -> Intent(Settings.ACTION_INPUT_METHOD_SETTINGS)
            else -> Intent(Settings.ACTION_SETTINGS)
        }
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        // App 在后台且没有悬浮窗豁免时，直接 startActivity 会被系统静默拦掉；
        // 改成推一条通知，用户点开就是合法前台启动。
        val background = !MainActivity.foreground
        if (background && !Settings.canDrawOverlays(ctx)) {
            return pushPanelEntry(ctx, intent, panel)
        }
        return runCatching {
            ctx.startActivity(intent)
            true
        }.getOrElse { pushPanelEntry(ctx, intent, panel) }
    }

    fun hasNotifAccess(ctx: Context): Boolean {
        val flat = Settings.Secure.getString(ctx.contentResolver, "enabled_notification_listeners") ?: ""
        return flat.split(':').any { it.contains(ctx.packageName) }
    }

    // ---------------------------------------------------------------- 输入 / 打开
    fun typeText(text: String): JSONObject {
        val svc = ControlAccessibilityService.instance
            ?: return JSONObject().put("ok", false).put("need", "accessibility")
                .put("msg", "要先在系统「无障碍」里打开 MirrorDeck，才能在手机上打字")
        val ok = svc.typeText(text)
        return if (ok) JSONObject().put("ok", true)
        else JSONObject().put("ok", false).put("msg", "手机上没有正在输入的输入框")
    }

    /** 电脑输入法通道：文字、退格、回车都交给当前 InputConnection。 */
    fun imeText(ctx: Context, op: String, text: String, count: Int = 1): JSONObject {
        val svc = MirrorImeService.instance
            ?: return if (isImeSelected(ctx)) {
                JSONObject().put("ok", false).put("need", "ime-focus")
                    .put("msg", "先在手机上点一下输入框，让 MirrorDeck 输入法接管")
            } else {
                JSONObject().put("ok", false).put("need", "ime")
                    .put("msg", "先在手机设置里启用并选中「MirrorDeck 输入法」")
            }
        return svc.handleRemote(op, text, count)
    }

    /** 给电脑端看输入法是否已启用/选中，以及当前输入框能不能写。 */
    fun imeStatus(ctx: Context): JSONObject {
        val imm = ctx.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        val service = MirrorImeService::class.java.name
        val enabled = imm.enabledInputMethodList.any {
            it.packageName == ctx.packageName && it.serviceName == service
        }
        val selected = isImeSelected(ctx)
        val svc = MirrorImeService.instance
        return JSONObject().put("ok", true)
            .put("active", selected)
            .put("enabled", enabled)
            .put("selected", selected)
            .put("bound", svc != null)
            .put("ready", svc?.hasTarget == true)
            .put("password", svc?.targetIsPassword == true)
            .put("target", svc?.targetPackage ?: "")
    }

    fun openUrl(ctx: Context, url: String): JSONObject = runCatching {
        val i = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        ctx.startActivity(i)
        JSONObject().put("ok", true)
    }.getOrElse { JSONObject().put("ok", false).put("msg", "打不开这个链接") }

    // ---------------------------------------------------------------- 小工具
    private fun isImeSelected(ctx: Context): Boolean {
        val raw = Settings.Secure.getString(
            ctx.contentResolver, Settings.Secure.DEFAULT_INPUT_METHOD
        ).orEmpty()
        val current = ComponentName.unflattenFromString(raw) ?: return false
        return current.packageName == ctx.packageName &&
            current.className == MirrorImeService::class.java.name
    }

    private fun hasCamera(ctx: Context): Boolean =
        ctx.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

    private fun wifiOn(ctx: Context): Boolean = runCatching {
        (ctx.getSystemService(Context.WIFI_SERVICE) as android.net.wifi.WifiManager).isWifiEnabled
    }.getOrDefault(false)

    private fun btOn(ctx: Context): Boolean = runCatching {
        val bm = ctx.getSystemService(Context.BLUETOOTH_SERVICE) as android.bluetooth.BluetoothManager
        bm.adapter?.isEnabled == true
    }.getOrDefault(false)

    private fun locationOn(ctx: Context): Boolean = runCatching {
        Settings.Secure.getInt(ctx.contentResolver, Settings.Secure.LOCATION_MODE, 0) != 0
    }.getOrDefault(false)
}
