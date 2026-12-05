package com.yingchuang.cast

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import androidx.core.content.ContextCompat
import org.json.JSONObject

/**
 * 后台待命：不投屏、App 退到后台甚至划掉之后，也保持一条到已配对电脑的
 * 轻量连接，电脑端的手电筒 / 勿扰 / 响铃 / 查找手机随时能落到手机上。
 *
 * 之前的手机控制全挂在投屏会话上，用户没在投屏（或手机 App 被切走）时
 * 电脑端一点就报"手机端 App 没连上"。这里用前台服务把连接常驻，
 * 投屏真正开始时让位给 CastService，投屏结束后再自动接回来。
 */
class BridgeService : Service() {

    companion object {
        private const val TAG = "BridgeService"
        private const val CHANNEL_ID = "yingchuang_bridge"
        private const val NOTIF_ID = 1002
        private const val ACTION_STOP = "com.yingchuang.cast.BRIDGE_STOP"

        @Volatile
        var running = false
            private set

        /** 想连上电脑的 IP，配对成功后由 MainActivity 写进来，重启也能续上。 */
        @Volatile
        var lastHost: String = ""

        fun start(ctx: Context) {
            runCatching {
                ContextCompat.startForegroundService(
                    ctx.applicationContext, Intent(ctx.applicationContext, BridgeService::class.java)
                )
            }.onFailure { Log.w(TAG, "start failed", it) }
        }

        fun stop(ctx: Context) {
            runCatching { ctx.stopService(Intent(ctx, BridgeService::class.java)) }
        }
    }

    private val main = Handler(Looper.getMainLooper())
    private var thread: Thread? = null

    @Volatile
    private var alive = false

    @Volatile
    private var client: NetClient? = null

    @Volatile
    private var rejected = false

    /** 电脑端「接续相机」时临时挂上的推流会话，同一时间只允许一个。 */
    private var camera: CameraStream? = null

    @Volatile
    private var cameraFacing = "back"

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannel()
        startForegroundSafely()
        alive = true
        running = true
        BridgeService.lastHost = PhonePrefs.of(this).devices().firstOrNull()?.host ?: lastHost
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            alive = false
            stopSelf()
            return START_NOT_STICKY
        }
        if (thread == null) {
            thread = Thread({ loop() }, "bridge-loop").apply {
                isDaemon = true
                start()
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        alive = false
        running = false
        stopCamera(notifyPc = false)
        runCatching { client?.close() }
        client = null
        thread = null
        super.onDestroy()
    }

    // ---------------------------------------------------------------- 连接
    private fun loop() {
        // 连不上时逐步退避，别每 8 秒就把手机的网络叫醒一次
        var backoff = 8000L
        while (alive) {
            // 正在投屏时这条连接必须让位，不然会把 CastService 的会话顶掉
            if (CastService.isRunning) {
                stopCamera(notifyPc = true)
                closeQuietly()
                sleep(3000)
                continue
            }
            val prefs = PhonePrefs.of(this)
            val dev = prefs.devices().firstOrNull()
            if (dev == null) {
                // 还没配对过：等用户扫码，半分钟看一次就够了
                closeQuietly()
                sleep(20_000)
                continue
            }
            BridgeService.lastHost = dev.host
            val c = NetClient(object : NetClient.Listener {
                override fun onJson(msg: JSONObject) {
                    cHolder?.let { onMessage(it, msg) }
                }

                override fun onDisconnected(reason: String) {
                    Log.i(TAG, "后台连接断开：$reason")
                }
            })
            cHolder = c
            client = c
            rejected = false
            if (!c.connect(dev.host, dev.port, 4000)) {
                cHolder = null
                client = null
                c.close()
                sleep(if (CastService.isRunning) 3000 else backoff)
                backoff = (backoff * 2).coerceAtMost(60_000)
                continue
            }
            backoff = 8000L
            c.sendJson(hello(dev))
            updateNotification("已连上 ${dev.name}，手机控制随时可用")

            var lastPing = 0L
            while (alive && c.connected) {
                if (CastService.isRunning) break
                val now = System.currentTimeMillis()
                if (now - lastPing > 10_000) {
                    // 电脑端读超时是 20 秒，这里 10 秒打一次心跳，链路不会被判死
                    runCatching {
                        c.sendJson(JSONObject().put("t", "ping").put("ts", now))
                    }
                    lastPing = now
                }
                sleep(1000)
            }
            cHolder = null
            client = null
            stopCamera(notifyPc = true)
            c.close()
            if (rejected) {
                // 配对码被电脑换掉了：别高频重试，等用户在 App 里重新连一次
                updateNotification("配对码已失效，打开 App 重新连一次电脑")
                sleep(60_000)
            } else if (!CastService.isRunning) {
                updateNotification("等待电脑端…")
                sleep(6000)
            }
        }
    }

    @Volatile
    private var cHolder: NetClient? = null

    private fun hello(dev: PairedDevice): JSONObject {
        val dm = resources.displayMetrics
        return JSONObject().apply {
            put("t", "hello")
            put("token", "")
            put("code", dev.code)
            put("name", Build.MODEL)
            put("model", Build.MODEL)
            put("android", Build.VERSION.RELEASE)
            put("ver", BuildConfig.VERSION_NAME)
            put("w", dm.widthPixels)
            put("h", dm.heightPixels)
            put("codec", "h264")
            // 告诉电脑：这只是后台待命的空连接，别当成投屏会话建解码器
            put("idle", 1)
        }
    }

    private fun onMessage(c: NetClient, msg: JSONObject) {
        when (msg.optString("t")) {
            "welcome" -> {
                rejected = false
                Log.i(TAG, "后台待命已连上电脑")
            }
            "reject" -> {
                rejected = true
                Log.w(TAG, "后台待命被电脑拒绝：${msg.optString("reason")}")
            }
            "phone" -> {
                val rid = msg.optInt("rid", 0)
                val act = msg.optString("act")
                if (act == "camera") {
                    main.post { handleCamera(c, msg, rid) }
                    return
                }
                if (act == "camera-page") {
                    main.post { handleCameraPage(c, rid) }
                    return
                }
                main.post {
                    val reply = PhoneRouter.handle(this, msg)
                    reply.put("t", "phone").put("rid", rid)
                    runCatching { c.sendJson(reply) }
                }
            }
            else -> Unit
        }
    }

    // ---------------------------------------------------------------- 相机
    /** 电脑端「接续相机」：把手机 App 切到相机页，不启动后台推流。 */
    private fun handleCameraPage(c: NetClient, rid: Int) {
        val reply = CameraLauncher.open(this)
        reply.put("t", "phone").put("rid", rid)
        runCatching { c.sendJson(reply) }
    }

    private fun handleCamera(c: NetClient, msg: JSONObject, rid: Int) {
        val on = msg.optBoolean("on", true)
        val reply = JSONObject().put("t", "phone").put("rid", rid)
        if (!on) {
            stopCamera(notifyPc = true)
            reply.put("ok", true)
            runCatching { c.sendJson(reply) }
            return
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            // 透明授权页会把系统弹窗顶出来；允许之后用户再点一次即可
            PermissionActivity.requestCamera(this)
            reply.put("ok", false).put("need", "camera")
                .put("msg", "手机已弹出相机授权，点“允许”后再点一次")
            runCatching { c.sendJson(reply) }
            return
        }
        val facing = msg.optString("facing", cameraFacing)
        cameraFacing = if (facing == "front") "front" else "back"
        startCameraForeground()
        acquireWakeLock()

        // 手机 App 正停在相机页时，CameraX 占着镜头；先退出去让 Camera2 接管。
        // 只在前台时切页，退到后台的 App 在 onPause 已经释放过 CameraX。
        val act = MainActivity.current
        val leavingCameraPage = act?.isCameraPageOpen() == true
        if (leavingCameraPage) act?.closeCameraPageForPc()

        if (camera == null) {
            camera = CameraStream(this, c) { state ->
                runCatching { c.sendJson(state) }
                val text = when (state.optString("state")) {
                    "on" -> "相机已打开，正在把画面送到电脑"
                    "error" -> state.optString("msg", "相机启动失败")
                    else -> "已连上 ${BridgeService.lastHost}，手机控制随时可用"
                }
                updateNotification(text)
            }
        }
        val cam = camera
        val face = cameraFacing
        // 给 CameraX 一点 unbind 时间，否则两边抢同一个 CameraDevice 会黑屏
        main.postDelayed({
            if (camera === cam) cam?.start(face)
        }, if (leavingCameraPage) 450L else 0L)
        reply.put("ok", true).put("facing", cameraFacing)
        runCatching { c.sendJson(reply) }
    }

    private fun startCameraForeground() {
        val notif = buildNotification("手机相机正在推送到电脑")
        runCatching {
            when {
                Build.VERSION.SDK_INT >= 34 -> startForeground(
                    NOTIF_ID, notif,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA or
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
                )
                Build.VERSION.SDK_INT >= 29 -> startForeground(
                    NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA
                )
                else -> startForeground(NOTIF_ID, notif)
            }
        }.onFailure { Log.w(TAG, "camera foreground failed", it) }
    }

    private fun stopCamera(notifyPc: Boolean) {
        val cam = camera
        camera = null
        if (cam != null) {
            cam.stop()
            // stop() 是异步投递到相机线程的，这里不阻塞主线程，稍后再释放
            main.postDelayed({ cam.release() }, 1200)
        }
        releaseWakeLock()
        if (notifyPc) {
            runCatching {
                cHolder?.sendJson(JSONObject().put("t", "camera").put("state", "off"))
            }
        }
        if (cam != null) updateNotification("已连上 ${BridgeService.lastHost}，手机控制随时可用")
    }

    private fun acquireWakeLock() {
        if (wakeLock?.isHeld == true) return
        runCatching {
            val pm = getSystemService(PowerManager::class.java)
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "MirrorDeck:camera").apply {
                setReferenceCounted(false)
                acquire(60 * 60 * 1000L)
            }
        }.onFailure { Log.w(TAG, "wake lock failed", it) }
    }

    private fun releaseWakeLock() {
        runCatching { if (wakeLock?.isHeld == true) wakeLock?.release() }
        wakeLock = null
    }

    private fun closeQuietly() {
        val c = cHolder
        cHolder = null
        client = null
        runCatching { c?.close() }
    }

    private fun sleep(ms: Long) {
        try {
            Thread.sleep(ms)
        } catch (_: InterruptedException) {
        }
    }

    // ---------------------------------------------------------------- 通知
    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val mgr = getSystemService(NotificationManager::class.java)
            val ch = NotificationChannel(
                CHANNEL_ID, "后台待命", NotificationManager.IMPORTANCE_MIN
            )
            ch.description = "App 退到后台后仍可接收电脑端的手机控制"
            ch.setShowBadge(false)
            mgr.createNotificationChannel(ch)
        }
    }

    private fun startForegroundSafely() {
        val paired = PhonePrefs.of(this).devices().isNotEmpty()
        val notif = buildNotification(
            if (paired) "手机控制已就绪" else "配对电脑后自动待命"
        )
        runCatching {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(
                    NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
                )
            } else {
                startForeground(NOTIF_ID, notif)
            }
        }.onFailure {
            // 系统不让常驻（极少见）：安静退出，不反复弹崩溃
            Log.w(TAG, "startForeground failed", it)
            alive = false
            stopSelf()
        }
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val stop = PendingIntent.getService(
            this, 1,
            Intent(this, BridgeService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("MirrorDeck · 后台待命")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setOngoing(true)
            .setShowWhen(false)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "停止", stop).build())
            .build()
    }

    private fun updateNotification(text: String) {
        runCatching {
            val mgr = getSystemService(NotificationManager::class.java)
            mgr.notify(NOTIF_ID, buildNotification(text))
        }
    }
}
