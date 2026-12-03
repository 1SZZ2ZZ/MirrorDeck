package com.yingchuang.cast

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import android.view.Surface
import android.view.WindowManager
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min

/**
 * 采集屏幕与播放音频并推送到 PC。
 * 音频走 AudioPlaybackCapture，抓的是“正在播放的声音”，所以手机静音时电脑端照样有声。
 */
class CastService : Service() {

    companion object {
        private const val TAG = "CastService"
        const val ACTION_START = "com.yingchuang.cast.START"
        const val ACTION_STOP = "com.yingchuang.cast.STOP"
        const val EXTRA_HOST = "host"
        const val EXTRA_PORT = "port"
        const val EXTRA_TOKEN = "token"
        const val EXTRA_CODE = "code"
        const val EXTRA_PC_NAME = "pc_name"
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        const val CHANNEL_ID = "cast_channel"
        const val NOTIF_ID = 1001

        @Volatile
        var isRunning = false
            private set

        /** 界面/悬浮控件拿它调暂停、截图、传文件；没有在投屏时是 null。 */
        @Volatile
        var instance: CastService? = null
            private set
    }

    @Volatile
    private var net: NetClient? = null
    private var projection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var encoder: MediaCodec? = null
    private var inputSurface: Surface? = null
    private var audio: AudioCapture? = null
    private var drainThread: Thread? = null
    private val pumping = AtomicBoolean(false)
    private val mainHandler = Handler(android.os.Looper.getMainLooper())
    private var heartbeat: Thread? = null
    // ---- 追剧优化：这些参数由电脑端下发，影响编码器怎么出力
    @Volatile
    private var vfr = true
    @Volatile
    private var hdr = false
    @Volatile
    private var denoiseLevel = "off"
    private var wakeLock: android.os.PowerManager.WakeLock? = null
    /** 所有 JSON 都从这条线程发，主线程只负责创建编码器这类必须主线程做的事。 */
    private val ioExec = java.util.concurrent.Executors.newSingleThreadExecutor { r ->
        Thread(r, "cast-io").apply { isDaemon = true }
    }

    private fun sendJsonBg(obj: JSONObject) {
        runCatching { ioExec.execute { runCatching { net?.sendJson(obj) } } }
    }

    /** 短信、相册查询最慢要几百毫秒，不能占着读循环，单独排队。 */
    private val mediaExec = java.util.concurrent.Executors.newSingleThreadExecutor { r ->
        Thread(r, "cast-media").apply { isDaemon = true }
    }

    /** 会话代号：每次开始都 +1，旧线程看到代号变了就自行退出。 */
    private val session = java.util.concurrent.atomic.AtomicInteger(0)
    private var closing = false
    private var pendingConfig: JSONObject? = null

    private var curHost = ""
    private var curPort = 8788
    private var curToken = ""
    private var curCode = ""
    private var curPcName = "电脑"
    private var reconnects = 0

    @Volatile
    private var videoFrames = 0L

    @Volatile
    private var videoBytes = 0L

    @Volatile
    private var droppedFrames = 0L

    /** 链路一时堵住（高码率/Wi-Fi 抖动）时，先丢几帧把管子放空，别把心跳一起堵死。 */
    @Volatile
    private var linkBusyUntil = 0L

    /** 手机端主动暂停：画面和声音都不发，但连接、心跳留着，恢复时不用重连。 */
    @Volatile
    private var paused = false

    /** 手机→电脑正在传文件：这期间视频丢帧让路，避免两个大流量互相挤。 */
    @Volatile
    private var transferring = false

    /** 最近一次 ping 的发出时间，用来算往返时延。 */
    @Volatile
    private var pingSentAt = 0L
    private var fileReceiver: FileReceiver? = null

    // 当前编码参数
    private var outW = 1080
    private var outH = 1920
    private var fps = 30
    private var bitrate = 8_000_000
    private var codecName = "h264"
    // 有的编码器不吃 CBR，撞过一次就老实回 VBR，别每次重试都再失败一遍
    private var cbrOk = true
    private var screenW = 1080
    private var screenH = 1920
    /** 电脑端要求的长边像素（0 = 不缩放，用屏幕原生分辨率） */
    private var sidePx = 1920
    // 转屏监听：虚拟显示尺寸必须跟着屏幕朝向走，否则横屏画面会被塞进竖屏画布
    private var displayListener: DisplayManager.DisplayListener? = null
    private var lastRotation = -1
    private var rotateToken = 0

    // 触摸手势暂存
    private var downX = 0f
    private var downY = 0f
    private var moved = false
    /** 拖动轨迹（x0,y0,x1,y1…）：抬手时按真实轨迹补一次 swipe，进度条才跟手 */
    private val movePts = ArrayList<Float>(64)

    // ------------------------------------------------------------ 实时推送
    // 手机收到新短信、相册里多了一张照片，主动推给电脑；电脑端不用再定时轮询。
    private var smsReceiver: android.content.BroadcastReceiver? = null
    private var mediaObserver: android.database.ContentObserver? = null
    private var lastImageId = -1L
    private val seenSms = HashMap<String, Long>()
    private val mediaPushTask = Runnable {
        runCatching { mediaExec.execute { pushNewPhotos() } }
    }

    private fun registerLivePush() {
        if (smsReceiver == null &&
            checkSelfPermission(android.Manifest.permission.RECEIVE_SMS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
        ) {
            val r = object : android.content.BroadcastReceiver() {
                override fun onReceive(ctx: Context?, intent: Intent?) {
                    if (intent?.action != android.provider.Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
                    val parts = android.provider.Telephony.Sms.Intents.getMessagesFromIntent(intent)
                    if (parts.isNullOrEmpty()) return
                    val first = parts[0]
                    val address = first.displayOriginatingAddress
                        ?: first.originatingAddress ?: "未知号码"
                    val body = parts.joinToString("") { it.displayMessageBody ?: "" }
                    if (body.isEmpty()) return
                    val at = first.timestampMillis.takeIf { it > 0 } ?: System.currentTimeMillis()
                    val key = "$address|$at|${body.hashCode()}"
                    synchronized(seenSms) {
                        // 一条长短信会被拆成几段广播，同一条只推一次
                        if (seenSms.containsKey(key)) return
                        seenSms[key] = at
                        if (seenSms.size > 300) {
                            seenSms.entries.minByOrNull { it.value }?.let { seenSms.remove(it.key) }
                        }
                    }
                    sendJsonBg(JSONObject().apply {
                        put("t", "sms-new")
                        put("id", "push-$at")
                        put("address", address)
                        put("body", body)
                        put("date", at)
                        put("read", false)
                    })
                }
            }
            val filter = android.content.IntentFilter(
                android.provider.Telephony.Sms.Intents.SMS_RECEIVED_ACTION
            )
            runCatching {
                if (Build.VERSION.SDK_INT >= 33) {
                    registerReceiver(r, filter, Context.RECEIVER_EXPORTED)
                } else {
                    registerReceiver(r, filter)
                }
                smsReceiver = r
            }.onFailure { Log.w(TAG, "sms receiver not registered", it) }
        }

        if (mediaObserver == null && mediaGranted()) {
            lastImageId = currentMaxImageId()
            val o = object : android.database.ContentObserver(mainHandler) {
                override fun onChange(selfChange: Boolean, uri: Uri?) {
                    // 拍完照系统会连着报好几次，等它安静下来再查
                    mainHandler.removeCallbacks(mediaPushTask)
                    mainHandler.postDelayed(mediaPushTask, 1500)
                }
            }
            runCatching {
                contentResolver.registerContentObserver(
                    MediaStore.Images.Media.EXTERNAL_CONTENT_URI, true, o
                )
                mediaObserver = o
            }.onFailure { Log.w(TAG, "media observer not registered", it) }
        }
    }

    private fun unregisterLivePush() {
        smsReceiver?.let { runCatching { unregisterReceiver(it) } }
        smsReceiver = null
        mediaObserver?.let { runCatching { contentResolver.unregisterContentObserver(it) } }
        mediaObserver = null
        mainHandler.removeCallbacks(mediaPushTask)
    }

    private fun currentMaxImageId(): Long = runCatching {
        contentResolver.query(
            MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
            arrayOf(MediaStore.Images.Media._ID),
            null, null,
            "${MediaStore.Images.Media._ID} DESC"
        )?.use { c -> if (c.moveToFirst()) c.getLong(0) else 0L } ?: 0L
    }.getOrDefault(0L)

    private fun pushNewPhotos() {
        if (!mediaGranted()) return
        val proj = arrayOf(
            MediaStore.Images.Media._ID,
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.SIZE,
            MediaStore.Images.Media.DATE_ADDED,
            MediaStore.Images.Media.MIME_TYPE,
        )
        val fresh = ArrayList<JSONObject>()
        runCatching {
            contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI, proj,
                "${MediaStore.Images.Media._ID} > ?", arrayOf(lastImageId.toString()),
                "${MediaStore.Images.Media._ID} ASC"
            )?.use { c ->
                while (c.moveToNext()) {
                    val id = c.getLong(0)
                    if (id <= lastImageId) continue
                    lastImageId = id
                    fresh.add(JSONObject().apply {
                        put("t", "photo-new")
                        put("id", id.toString())
                        put("name", c.getString(1) ?: "IMG_$id")
                        put("size", c.getLong(2))
                        put("date", c.getLong(3) * 1000)
                        put("mime", c.getString(4) ?: "image/jpeg")
                    })
                }
            }
        }.onFailure { Log.w(TAG, "photo push failed", it) }
        for (obj in fresh) sendJsonBg(obj)
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        createChannel()
        measureScreen()
        val p = PhonePrefs.of(this)
        // 上次进程被杀可能把音量留在 0，这里先还原再开新会话
        runCatching {
            val stale = p.castSavedVolume
            if (stale >= 0) {
                val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
                am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, stale, 0)
                p.castSavedVolume = -1
            }
        }
        sidePx = p.sidePx()
        fps = p.fps
        bitrate = p.bitrateMbps * 1_000_000
        codecName = p.codec
        fileReceiver = FileReceiver(this).apply {
            onDone = { name -> CastState.notice("已收到电脑发来的「$name」") }
            onError = { err -> CastState.notice(err) }
        }
        registerLivePush()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                teardown(notifyPc = true)
                CastState.update("已停止投屏", "点「扫码连接电脑」可以重新开始")
                stopSelf()
                return START_NOT_STICKY
            }
            else -> {
                val host = intent?.getStringExtra(EXTRA_HOST)
                val token = intent?.getStringExtra(EXTRA_TOKEN) ?: ""
                val code = intent?.getStringExtra(EXTRA_CODE) ?: ""
                val pcName = intent?.getStringExtra(EXTRA_PC_NAME) ?: "电脑"
                val port = intent?.getIntExtra(EXTRA_PORT, 8788) ?: 8788
                val resultCode = intent?.getIntExtra(EXTRA_RESULT_CODE, 0) ?: 0
                @Suppress("DEPRECATION")
                val data: Intent? = intent?.getParcelableExtra(EXTRA_RESULT_DATA)
                if (host == null || data == null) {
                    CastState.update("启动参数不完整", "请重新扫码")
                    stopSelf()
                    return START_NOT_STICKY
                }
                // 关键：上一轮服务还没退干净时，新的投屏请求必须重新起一遍，
                // 不能因为 isRunning 为 true 就把新会话丢掉。
                if (isRunning) {
                    Log.i(TAG, "restart requested, closing previous session")
                    teardown(notifyPc = true)
                }
                startForegroundSafely(pcName)
                begin(host, port, token, code, resultCode, data, pcName)
            }
        }
        return START_STICKY
    }

    private fun startForegroundSafely(pcName: String) {
        val notif = buildNotification("正在连接 $pcName…")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    // ------------------------------------------------------------------ 启动
    private fun begin(
        host: String,
        port: Int,
        token: String,
        code: String,
        resultCode: Int,
        data: Intent,
        pcName: String,
    ) {
        val mySession = session.incrementAndGet()
        isRunning = true
        closing = false
        pendingConfig = null
        reconnects = 0
        videoFrames = 0
        videoBytes = 0
        droppedFrames = 0
        linkBusyUntil = 0
        curHost = host
        curPort = port
        curToken = token
        curCode = code
        curPcName = pcName
        paused = false
        transferring = false
        CastState.paused = false
        CastState.pcName = pcName
        CastState.setLatency(-1)
        acquireWakeLock()
        startRotationWatch(mySession)
        CastState.update("正在连接 $pcName…", "$host:$port · 等待电脑响应")
        Thread({ connectAndRun(mySession, resultCode, data, startProjection = true) }, "cast-connect").start()
    }

    private fun buildListener(mySession: Int) = object : NetClient.Listener {
        override fun onJson(msg: JSONObject) = handleMessage(msg)

        override fun onFileFrame(data: ByteArray) {
            fileReceiver?.onFrame(data)
        }

        override fun onDisconnected(reason: String) {
            if (closing || session.get() != mySession) return
            Log.i(TAG, "disconnected: $reason")
            mainHandler.post {
                if (closing || session.get() != mySession) return@post
                if (projection != null && reconnects < 2 && PhonePrefs.of(this@CastService).autoReconnect) {
                    // 编码器还在跑，只是链路断了：直接重连，不用重新授权录屏
                    reconnects++
                    audio?.stop()
                    audio = null
                    CastState.update("连接中断，正在重连…", "$reason · 第 $reconnects 次", true)
                    Thread({
                        Thread.sleep(800)
                        if (!closing && session.get() == mySession) {
                            connectAndRun(mySession, 0, null, startProjection = false)
                        }
                    }, "cast-reconnect").start()
                } else {
                    CastState.update("连接已断开", reason, false)
                    teardown(notifyPc = false)
                    stopSelf()
                }
            }
        }
    }

    private fun connectAndRun(mySession: Int, resultCode: Int, data: Intent?, startProjection: Boolean) {
        val client = NetClient(buildListener(mySession))
        var ok = false
        for (attempt in 1..3) {
            if (closing || session.get() != mySession) return
            if (client.connect(curHost, curPort, 5000)) {
                ok = true
                break
            }
            CastState.update("正在连接 $curPcName…", "第 $attempt 次没连上，正在重试", true)
            try {
                Thread.sleep(700)
            } catch (e: InterruptedException) {
                return
            }
        }
        if (!ok) {
            CastState.update("连不上电脑", "确认手机和电脑在同一个 Wi-Fi，电脑端「无线配对」页要开着")
            notify("连不上电脑 $curHost:$curPort")
            mainHandler.post {
                if (session.get() == mySession) {
                    teardown(notifyPc = false)
                    stopSelf()
                }
            }
            return
        }
        if (closing || session.get() != mySession) {
            client.close()
            return
        }
        net = client
        // 已经连上电脑了，把攒着的手机通知补发过去，之后来一条推一条
        NotificationBridge.attach { sendJsonBg(it) }
        client.sendJson(JSONObject().apply {
            put("t", "hello")
            put("token", curToken)
            put("code", curCode)
            put("name", Build.MODEL)
            put("model", Build.MODEL)
            put("android", Build.VERSION.RELEASE)
            put("ver", BuildConfig.VERSION_NAME)
            put("w", outW)
            put("h", outH)
            put("codec", codecName)
        })
        updateNotification("已连接 $curPcName")
        startHeartbeat(mySession)
        startStats(mySession)
        if (startProjection && data != null) {
            mainHandler.post {
                if (session.get() == mySession) startProjection(resultCode, data, mySession)
            }
        } else {
            // 重连：编码器还在，只要把音频接回来并把参数再报一次
            mainHandler.post {
                if (closing || session.get() != mySession) return@post
                if (audio == null) startAudio()
                sendJsonBg(JSONObject().apply {
                    put("t", "start")
                    put("w", outW)
                    put("h", outH)
                    put("codec", codecName)
                })
                CastState.update("已重新连上 $curPcName", "继续投屏", true)
            }
        }
    }

    private fun startHeartbeat(mySession: Int) {
        heartbeat?.let { return }
        heartbeat = Thread({
            while (!closing && session.get() == mySession) {
                // 带上时间戳：电脑端原样回一个 pong，就能算出这一段链路的往返时延
                pingSentAt = System.currentTimeMillis()
                runCatching {
                    net?.sendJson(JSONObject().put("t", "ping").put("ts", pingSentAt))
                }
                try {
                    Thread.sleep(4000)
                } catch (e: InterruptedException) {
                    return@Thread
                }
            }
        }, "cast-heartbeat").apply { isDaemon = true; start() }
    }

    /** 每秒把发送帧数回报到界面 —— 0 帧就说明编码器没出画面，问题不在网络。 */
    private fun startStats(mySession: Int) {
        Thread({
            var last = 0L
            var first = true
            while (!closing && session.get() == mySession) {
                try {
                    Thread.sleep(1000)
                } catch (e: InterruptedException) {
                    return@Thread
                }
                if (closing || session.get() != mySession) return@Thread
                val total = videoFrames
                val delta = if (first) 0L else total - last
                first = false
                last = total
                val mb = videoBytes / (1024 * 1024)
                // 手机端播放进度：电脑端据此画进度条、支持拖动跳转
                runCatching {
                    val snap = MediaBridge.inspect(this)
                    net?.sendJson(JSONObject().apply {
                        put("t", "media")
                        put("ok", snap.has)
                        put("playing", snap.playing)
                        put("pos", snap.pos)
                        put("dur", snap.dur)
                        put("title", snap.title)
                        put("artist", snap.artist)
                        put("app", snap.app)
                        put("pkg", snap.pkg)
                        put("volume", snap.volume)
                        put("muted", snap.muted)
                    })
                }
                mainHandler.post {
                    if (closing || session.get() != mySession) return@post
                    CastState.metrics(delta.toInt(), outW, outH, paused)
                    if (paused) {
                        // 暂停时不改写状态文案，恢复时再回到"正在投屏"
                    } else if (total == 0L) {
                        CastState.update("已连上电脑，但编码器没有出画面", "稍等几秒；一直 0 帧说明这台手机的录屏编码被系统拦了", true)
                    } else {
                        CastState.update(
                            "正在投屏 · $delta fps",
                            "$outW×$outH · 已发送 $total 帧 · $mb MB",
                            true
                        )
                    }
                }
            }
        }, "cast-stats").apply { isDaemon = true; start() }
    }

    private fun startProjection(resultCode: Int, data: Intent, mySession: Int) {
        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val proj = try {
            mgr.getMediaProjection(resultCode, data)
        } catch (e: Exception) {
            Log.w(TAG, "getMediaProjection failed", e)
            failToPc("拿不到录屏授权（${e.javaClass.simpleName}）：请重新扫码，并在系统弹窗里点“立即开始”")
            return
        }
        if (proj == null) {
            failToPc("拿不到录屏授权：系统返回了空授权，请重新扫码")
            return
        }
        projection = proj
        proj.registerCallback(object : MediaProjection.Callback() {
            override fun onStop() {
                Log.i(TAG, "projection stopped by system")
                // 上一轮会话被我们主动 stop 时也会回调，别让它把新会话带走
                if (session.get() != mySession) return
                CastState.update("投屏已结束", "系统收回了录屏权限")
                teardown(notifyPc = true)
                stopSelf()
            }
        }, mainHandler)

        // 电脑端可能在 hello 之后就下发了清晰度配置，先压着，等编码器起来再应用
        if (!startVideo()) return
        startAudio()
        pendingConfig?.let { cfg ->
            pendingConfig = null
            mainHandler.post { applyConfigFrom(cfg) }
        }
        sendJsonBg(JSONObject().apply {
            put("t", "start")
            put("w", outW)
            put("h", outH)
            put("codec", codecName)
        })
        updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
        CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps")
    }

    // ------------------------------------------------------------------ 视频
    private fun startVideo(): Boolean {
        // 机型不一定有 HEVC / AV1 硬件编码器，按优先级逐个试，失败就退回 H.264
        val candidates = when (codecName) {
            "h265" -> listOf("h265" to MediaFormat.MIMETYPE_VIDEO_HEVC, "h264" to MediaFormat.MIMETYPE_VIDEO_AVC)
            "av1" -> listOf("av1" to MediaFormat.MIMETYPE_VIDEO_AV1, "h264" to MediaFormat.MIMETYPE_VIDEO_AVC)
            else -> listOf("h264" to MediaFormat.MIMETYPE_VIDEO_AVC)
        }
        val reasons = StringBuilder()
        for ((name, mime) in candidates) {
            // 参数组合从“最想要”到“最保守”：带/不带 SPS/PPS 前缀、
            // VFR 不被支持就退回固定帧率、HDR 不被支持就退回 SDR。
            val tries = LinkedHashSet<Triple<Boolean, Boolean, Boolean>>()
            tries.add(Triple(vfr, hdr, true))
            tries.add(Triple(vfr, hdr, false))
            if (vfr) {
                tries.add(Triple(false, hdr, true))
                tries.add(Triple(false, hdr, false))
            }
            if (hdr) {
                tries.add(Triple(vfr, false, true))
                tries.add(Triple(vfr, false, false))
            }
            for ((useVfr, useHdr, prepend) in tries) {
                try {
                    encodeWith(name, mime, prepend, useVfr, useHdr)
                    if (name != codecName) {
                        Log.w(TAG, "编码器回退为 $name")
                        notify("这台手机不支持所选编码，已回退为 ${name.uppercase()}")
                    }
                    if (hdr && !useHdr) notify("这台手机的编码器不支持 HDR，已按普通画面推流")
                    if (vfr && !useVfr) Log.w(TAG, "编码器不支持 VFR，已退回固定帧率")
                    return true
                } catch (e: Exception) {
                    Log.w(TAG, "startVideo $name vfr=$useVfr hdr=$useHdr prepend=$prepend failed", e)
                    reasons.append("${name.uppercase()}(${e.javaClass.simpleName}) ")
                    // 编码器不吃 CBR 时别在每次重试里再撞一次，直接退回 VBR
                    cbrOk = false
                    stopVideo()
                }
            }
        }
        val detail = "编码器启动失败：${reasons.toString().trim()}"
        CastState.update("无法启动编码", detail)
        notify(detail)
        failToPc(detail)
        return false
    }

    /** 失败原因先发给电脑再收摊 —— 否则用户只能看到一个"连不上"，什么信息都没有。 */
    private fun failToPc(text: String) {
        Log.w(TAG, "fail: $text")
        val payload = JSONObject().apply {
            put("t", "info")
            put("level", "error")
            put("text", text)
        }
        // 这句必须真的送到，才允许收摊，所以最多等 800ms
        runCatching {
            ioExec.submit { runCatching { net?.sendJson(payload) } }
                .get(800, java.util.concurrent.TimeUnit.MILLISECONDS)
        }
        CastState.update("投屏失败", text, false)
        mainHandler.postDelayed({
            teardown(notifyPc = false)
            stopSelf()
        }, 400)
    }

    /**
     * 默认走硬编；用户在设置里关掉"硬件编解码"时，优先挑系统里的软件编码器。
     * 少数机型（尤其老麒麟）硬编一开就花屏，软编虽然吃 CPU 但画面稳。
     */
    private fun createEncoder(mime: String): MediaCodec {
        if (PhonePrefs.of(this).hardwareCodec) return MediaCodec.createEncoderByType(mime)
        runCatching {
            for (info in android.media.MediaCodecList(android.media.MediaCodecList.REGULAR_CODECS).codecInfos) {
                if (!info.isEncoder || !info.isSoftwareOnly) continue
                if (!info.supportedTypes.any { it.equals(mime, ignoreCase = true) }) continue
                return MediaCodec.createByCodecName(info.name)
            }
        }
        notify("这台手机没有可用的软件编码器，仍用硬件编码")
        return MediaCodec.createEncoderByType(mime)
    }

    private fun encodeWith(name: String, mime: String, prepend: Boolean, useVfr: Boolean, useHdr: Boolean) {
        val proj = projection ?: throw IllegalStateException("没有录屏授权")
        val format = MediaFormat.createVideoFormat(mime, outW, outH).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            setInteger(MediaFormat.KEY_BIT_RATE, bitrate)
            if (useVfr) {
                // 跟随内容帧率：不指定固定帧率，只给一个上限。
                // 视频是 24 帧就只出 24 帧，不会因为强行按 30 帧输出而重复帧、看着顿。
                setInteger(MediaFormat.KEY_MAX_FPS_TO_ENCODER, 60)
            } else {
                setInteger(MediaFormat.KEY_FRAME_RATE, fps)
            }
            // 关键帧 2 秒一个：1 秒太密，每秒都甩一个大包，TCP 缓冲一堵
            // 后面的帧就排队，观感正好是"不卡，但一秒顿一下"。
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2)
            // 屏幕千万不动的场景（看文档、停在菜单）编码器本来会一帧都不出，
            // 电脑端只能看到"画面定住"，分不清是静止还是卡死。
            // 让它每 200ms 重发上一帧：静止画面只有极小的 P 帧，代价可以忽略。
            runCatching {
                setInteger(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 200_000)
            }
            // 码率控制用 CBR：VBR 遇到画面突变（追剧的打斗、镜头切换）会甩出尖峰，
            // 瞬时顶到平均码率的三四倍，链路上其他包一起排队，看着就是"轻微不流畅"。
            // 编码器不吃 CBR 时退回 VBR，并且记住别再试（cbrOk）。
            if (cbrOk) {
                runCatching {
                    setInteger(
                        MediaFormat.KEY_BITRATE_MODE,
                        MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR
                    )
                }.onFailure {
                    cbrOk = false
                    setInteger(
                        MediaFormat.KEY_BITRATE_MODE,
                        MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR
                    )
                }
            } else {
                setInteger(
                    MediaFormat.KEY_BITRATE_MODE,
                    MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR
                )
            }
            if (denoiseLevel != "off") {
                // 低码率时限制 QP 上限，编码器不会为了省流量把画面压成一块块马赛克
                runCatching {
                    setInteger(
                        MediaFormat.KEY_VIDEO_QP_MAX,
                        if (denoiseLevel == "strong") 38 else 44
                    )
                }
            }
            if (useHdr && mime == MediaFormat.MIMETYPE_VIDEO_HEVC) {
                // HDR 直通：HEVC Main10，让电脑端按 10bit 解码再做 HDR→SDR 映射
                runCatching {
                    setInteger(
                        MediaFormat.KEY_PROFILE,
                        MediaCodecInfo.CodecProfileLevel.HEVCProfileMain10
                    )
                }
            }
            if (prepend) {
                // 每个关键帧带 SPS/PPS：电脑端中途重连或重启解码器也能马上出画面
                setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1)
            }
        }
        // 注意：configure 失败后同一个 codec 实例不能复用，必须重新 create
        val codec = createEncoder(mime)
        try {
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            val surface = codec.createInputSurface()
            inputSurface = surface
            codec.start()
            encoder = codec
            val vd = proj.createVirtualDisplay(
                "yingchuang",
                outW,
                outH,
                resources.displayMetrics.densityDpi,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                surface,
                null,
                null
            )
            if (vd == null) throw IllegalStateException("createVirtualDisplay 返回空")
            virtualDisplay = vd
            codecName = name
            pumping.set(true)
            drainThread = Thread({ drainLoop(codec) }, "video-drain").apply { isDaemon = true; start() }
        } catch (e: Exception) {
            runCatching { codec.stop() }
            runCatching { codec.release() }
            throw e
        }
    }

    private fun drainLoop(codec: MediaCodec) {        val info = MediaCodec.BufferInfo()
        val gen = session.get()
        while (pumping.get()) {
            // 会话已经换了就别再往里塞旧编码器的数据
            if (session.get() != gen) break
            try {
                val index = codec.dequeueOutputBuffer(info, 10_000)
                if (index >= 0) {
                    if (info.size > 0) {
                        val buf = codec.getOutputBuffer(index)
                        if (buf != null) {
                            val bytes = ByteArray(info.size)
                            buf.position(info.offset)
                            buf.get(bytes, 0, info.size)
                            // 暂停、传文件、链路恢复期：这一帧直接丢，但仍要走 releaseOutputBuffer，
                            // 否则编码器的输出缓冲会被占满、整条流水线一起卡死。
                            if (paused || transferring || SystemClock.elapsedRealtime() < linkBusyUntil) {
                                droppedFrames++
                            } else {
                                // 每次都用当前的连接：重连之后帧要继续往新 socket 上发
                                val t0 = SystemClock.elapsedRealtime()
                                net?.sendVideo(bytes, 0, bytes.size)
                                val cost = SystemClock.elapsedRealtime() - t0
                                if (cost > 250) {
                                    // 一次写卡了 250ms 以上，基本就是发送缓冲满了：
                                    // 继续硬塞只会让心跳、拖动指令也排在后面，干脆先丢半秒。
                                    linkBusyUntil = SystemClock.elapsedRealtime() + 500
                                    Log.w(TAG, "link congested, dropping frames for 500ms (write=$cost ms)")
                                }
                                videoFrames++
                                videoBytes += bytes.size.toLong()
                            }
                        }
                    }
                    codec.releaseOutputBuffer(index, false)
                }
            } catch (e: IllegalStateException) {
                Log.w(TAG, "encoder stopped", e)
                break
            } catch (e: Exception) {
                Log.w(TAG, "drain error", e)
                break
            }
        }
    }

    private fun stopVideo() {
        pumping.set(false)
        drainThread?.join(600)
        drainThread = null
        runCatching { virtualDisplay?.release() }
        virtualDisplay = null
        runCatching { encoder?.stop() }
        runCatching { encoder?.release() }
        encoder = null
        runCatching { inputSurface?.release() }
        inputSurface = null
    }

    // ------------------------------------------------------------------ 音频
    private fun startAudio() {
        val proj = projection ?: return
        val client = net ?: return
        mutePhoneForCast()
        audio = AudioCapture(client, { proj }, { audioAllowed() }).also { it.start() }
    }

    /**
     * 采集点在系统音量之前（AudioPlaybackCapture 抓的是 app 播放流），
     * 所以手机这一路静音不会影响送到电脑的声音，不用再做"静音就不发"的判断。
     */
    private fun audioAllowed(): Boolean = true

    // -------------------------------------------------------------- 手机静音
    private var savedMusicVolume = -1
    private var phoneMuted = false

    /** 投屏期间把手机媒体音量压到 0；断开时还原成投屏前的值。 */
    private fun mutePhoneForCast() {
        if (savedMusicVolume >= 0) return
        val p = PhonePrefs.of(this)
        if (!p.mutePhoneOnCast) return
        runCatching {
            val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
            val cur = am.getStreamVolume(android.media.AudioManager.STREAM_MUSIC)
            savedMusicVolume = cur
            p.castSavedVolume = cur
            am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, 0, 0)
            phoneMuted = true
        }
    }

    private fun restorePhoneVolume() {
        val p = PhonePrefs.of(this)
        val target = if (savedMusicVolume >= 0) savedMusicVolume else p.castSavedVolume
        if (target >= 0) {
            runCatching {
                val am = getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
                am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, target, 0)
            }
        }
        savedMusicVolume = -1
        phoneMuted = false
        runCatching { p.castSavedVolume = -1 }
    }

    // ------------------------------------------------------------ 短信 / 相册
    private fun smsGranted(): Boolean =
        checkSelfPermission(android.Manifest.permission.READ_SMS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED

    private fun mediaGranted(): Boolean {
        val perm =
            if (android.os.Build.VERSION.SDK_INT >= 33) android.Manifest.permission.READ_MEDIA_IMAGES
            else android.Manifest.permission.READ_EXTERNAL_STORAGE
        return checkSelfPermission(perm) == android.content.pm.PackageManager.PERMISSION_GRANTED
    }

    private fun sendSmsList(rid: Int, limit: Int) {
        val out = JSONObject().put("t", "sms-list").put("rid", rid)
        if (!smsGranted()) {
            sendJsonBg(out.put("err", "no-sms-permission"))
            return
        }
        val items = org.json.JSONArray()
        try {
            contentResolver.query(
                android.net.Uri.parse("content://sms/inbox"),
                arrayOf("_id", "address", "body", "date", "read"),
                null, null, "date DESC"
            )?.use { c ->
                var n = 0
                while (c.moveToNext() && n < limit) {
                    items.put(JSONObject().apply {
                        put("id", c.getString(0) ?: "")
                        put("address", c.getString(1) ?: "")
                        put("body", c.getString(2) ?: "")
                        put("date", c.getLong(3))
                        put("read", c.getInt(4) == 1)
                    })
                    n++
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "sms query failed", e)
            sendJsonBg(out.put("err", "read-failed"))
            return
        }
        sendJsonBg(out.put("items", items))
    }

    private fun sendPhotoList(rid: Int, limit: Int) {
        val out = JSONObject().put("t", "photo-list").put("rid", rid)
        if (!mediaGranted()) {
            sendJsonBg(out.put("err", "no-media-permission"))
            return
        }
        val items = org.json.JSONArray()
        try {
            contentResolver.query(
                android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                arrayOf("_id", "_display_name", "_size", "date_modified", "mime_type"),
                null, null, "date_modified DESC"
            )?.use { c ->
                var n = 0
                while (c.moveToNext() && n < limit) {
                    items.put(JSONObject().apply {
                        put("id", c.getString(0) ?: "")
                        put("name", c.getString(1) ?: "IMG")
                        put("size", c.getLong(2))
                        put("date", c.getLong(3) * 1000L)
                        put("mime", c.getString(4) ?: "image/jpeg")
                    })
                    n++
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "photo query failed", e)
            sendJsonBg(out.put("err", "read-failed"))
            return
        }
        sendJsonBg(out.put("items", items))
    }

    private fun sendPhotoBytes(rid: Int, pid: String, name: String) {
        val client = net
        val out = JSONObject().put("t", "photo-end").put("rid", rid)
        if (client == null) return
        if (!mediaGranted()) {
            sendJsonBg(JSONObject().put("t", "photo-end").put("rid", rid).put("err", "no-media-permission"))
            return
        }
        val idNum = pid.toLongOrNull()
        if (idNum == null) {
            sendJsonBg(out.put("err", "not-found"))
            return
        }
        val uri = android.content.ContentUris.withAppendedId(
            android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, idNum
        )
        var total = -1L
        runCatching {
            contentResolver.openAssetFileDescriptor(uri, "r")?.use { total = it.length }
        }
        val buf = ByteArray(64 * 1024)
        try {
            val input = contentResolver.openInputStream(uri)
            if (input == null) {
                sendJsonBg(out.put("err", "not-found"))
                return
            }
            input.use { stream ->
                client.sendJson(
                    JSONObject().put("t", "photo-head").put("rid", rid)
                        .put("size", total).put("name", name)
                )
                val tag = ByteArray(4)
                tag[0] = ((rid ushr 24) and 0xFF).toByte()
                tag[1] = ((rid ushr 16) and 0xFF).toByte()
                tag[2] = ((rid ushr 8) and 0xFF).toByte()
                tag[3] = (rid and 0xFF).toByte()
                while (true) {
                    val n = stream.read(buf)
                    if (n <= 0) break
                    val frame = ByteArray(4 + n)
                    System.arraycopy(tag, 0, frame, 0, 4)
                    System.arraycopy(buf, 0, frame, 4, n)
                    client.sendImage(frame, 0, frame.size)
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "photo read failed", e)
            sendJsonBg(out.put("err", "read-failed"))
            return
        }
        sendJsonBg(out)
    }

    // ------------------------------------------------------------------ 消息
    private fun handleMessage(msg: JSONObject) {
        when (msg.optString("t")) {
            "config" -> {
                if (projection == null) {
                    // 编码器还没起来，先记下，等 startProjection 里再执行
                    pendingConfig = msg
                } else {
                    applyConfigFrom(msg)
                }
            }
            "touch" -> handleTouch(
                msg.optString("a"),
                msg.optDouble("x", 0.5).toFloat(),
                msg.optDouble("y", 0.5).toFloat()
            )
            "notif-dismiss" -> NotificationBridge.dismiss(msg.optString("key"))
            "notif-dismiss-all" -> NotificationBridge.dismissAll()
            "cinema" -> {
                val newVfr = msg.optBoolean("vfr", vfr)
                val newHdr = msg.optBoolean("hdr", hdr)
                val newDenoise = msg.optString("denoise", denoiseLevel)
                val changed = newVfr != vfr || newHdr != hdr || newDenoise != denoiseLevel
                vfr = newVfr
                hdr = newHdr
                denoiseLevel = newDenoise
                // 这些开关只影响编码器参数，编码器在跑就重建一次（编码器不在跑则下次自然生效）
                if (changed && projection != null && encoder != null) {
                    mainHandler.postDelayed({
                        if (projection == null || closing || encoder == null) return@postDelayed
                        stopVideo()
                        if (startVideo()) {
                            sendJsonBg(JSONObject().apply {
                                put("t", "start")
                                put("w", outW)
                                put("h", outH)
                                put("codec", codecName)
                            })
                        }
                    }, 300)
                }
            }
            "reboot-encoder" -> {
                // 电脑端发现画面停了（心跳还在、视频帧不来），让这边重开一次编码器。
                // 切 4K、播放器抢解码器、HDR 切换之后编码器卡死，重开一次基本都能接上。
                mainHandler.postDelayed({
                    if (closing || projection == null || encoder == null) return@postDelayed
                    Log.w(TAG, "pc asked to restart encoder")
                    stopVideo()
                    if (startVideo()) {
                        sendJsonBg(JSONObject().apply {
                            put("t", "start")
                            put("w", outW)
                            put("h", outH)
                            put("codec", codecName)
                        })
                        CastState.update("画面刚刚卡住了", "已自动重启编码，正在恢复…", true)
                    } else {
                        CastState.update("画面卡住了，重启编码失败", "点「停止投屏」后重新扫码", false)
                    }
                }, 250)
            }
            "media_cmd" -> {
                val act = msg.optString("act")
                val ratio = msg.optDouble("ratio", 0.0).toFloat()
                val sec = msg.optInt("sec", if (act == "volume") msg.optInt("level", 50) else 10)
                val ok = MediaBridge.command(this, act, ratio, sec)
                if (!ok && act != "volume" && act != "mute_toggle") {
                    sendJsonBg(JSONObject().apply {
                        put("t", "info")
                        put("level", "warn")
                        put("text", "手机端没有读到正在播放的视频（请在系统设置里给MirrorDeck开启「通知使用权」）")
                    })
                }
            }
            "sms-list" -> {
                val rid = msg.optInt("rid", 0)
                val limit = msg.optInt("limit", 300).coerceIn(1, 2000)
                mediaExec.execute { sendSmsList(rid, limit) }
            }
            "photo-list" -> {
                val rid = msg.optInt("rid", 0)
                val limit = msg.optInt("limit", 60).coerceIn(1, 1000)
                mediaExec.execute { sendPhotoList(rid, limit) }
            }
            "photo-get" -> {
                val rid = msg.optInt("rid", 0)
                val pid = msg.optString("id")
                val name = msg.optString("name")
                mediaExec.execute { sendPhotoBytes(rid, pid, name) }
            }
            "key" -> handleKey(msg.optString("k"))
            "clip" -> {
                val text = msg.optString("text")
                if (text.isNotEmpty()) {
                    val cm = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("pc", text))
                }
            }
            "bye" -> {
                teardown(notifyPc = false)
                CastState.update("电脑端已断开", "投屏结束", false)
                stopSelf()
            }
            "pong" -> {
                val ts = msg.optLong("ts", 0L)
                if (ts > 0) {
                    // 单程大约是一半往返；显示上取整到毫秒就够了
                    val half = ((System.currentTimeMillis() - ts) / 2).toInt()
                    CastState.setLatency(half.coerceIn(0, 999))
                }
            }
            "reject" -> {
                teardown(notifyPc = false)
                if (msg.optString("reason") == "code") {
                    CastState.update("配对信息不对", "电脑端可能刷新过二维码，重新扫一次即可", false)
                } else {
                    CastState.update("二维码已过期", "电脑端刷新过二维码，请重新扫一次", false)
                }
                stopSelf()
            }
        }
    }

    private fun applyConfigFrom(msg: JSONObject) {
        val newFps = msg.optInt("fps", fps)
        val newMbps = msg.optInt("bitrate_mbps", bitrate / 1_000_000)
        val newCodec = msg.optString("codec", codecName)
        val side = when (msg.optString("resolution")) {
            "1080p" -> 1920
            "720p" -> 1280
            "480p" -> 854
            "custom" -> msg.optInt("custom_side", 1440)
            else -> 0
        }
        // 必须回主线程：MediaCodec 与 VirtualDisplay 都在主线程创建
        mainHandler.post { applyConfig(side, newFps, newMbps, newCodec) }
    }

    private fun applyConfig(sidePx: Int, newFps: Int, newMbps: Int, newCodec: String) {
        if (projection == null) return
        this.sidePx = sidePx
        val (targetW, targetH) = computeOutSize()
        val targetFps = newFps.coerceIn(10, 60)
        val targetBitrate = newMbps.coerceIn(1, 50) * 1_000_000
        val targetCodec = if (newCodec.isBlank()) codecName else newCodec
        // 参数没变就别折腾编码器 —— 电脑端连上就下发一次配置，
        // 之前这里会立刻重建编码器，部分机型第二次创建直接失败，然后整条链路就断了。
        if (targetW == outW && targetH == outH && targetFps == fps &&
            targetBitrate == bitrate && targetCodec == codecName &&
            encoder != null && pumping.get()
        ) {
            return
        }
        stopVideo()
        outW = targetW
        outH = targetH
        fps = targetFps
        bitrate = targetBitrate
        codecName = targetCodec
        // 释放和重新申请编码器之间留一点空档，华为/荣耀这类 ROM 上紧接着创建容易失败
        mainHandler.postDelayed({
            if (projection == null || closing) return@postDelayed
            if (!startVideo()) return@postDelayed
            sendJsonBg(JSONObject().apply {
                put("t", "start")
                put("w", outW)
                put("h", outH)
                put("codec", codecName)
            })
            updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
            CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps")
        }, 250)
    }

    private fun handleTouch(action: String, nx: Float, ny: Float) {
        val svc = ControlAccessibilityService.instance
        if (svc == null) {
            notify("请在 App 内开启“反向控制”无障碍服务")
            // 顺手告诉电脑端，那边能弹一条可见的提示，不用去手机上看
            sendJsonBg(JSONObject().apply { put("t", "control-hint") })
            return
        }
        val x = nx.coerceIn(0f, 1f) * screenW
        val y = ny.coerceIn(0f, 1f) * screenH
        // 灵敏度 1..10：越高，判定"拖动"的位移阈值越小、滑动更快
        val sens = sensitivity().coerceIn(1, 10)
        val threshold = screenW * (0.030f - sens * 0.0022f)
        when (action) {
            "down" -> {
                downX = x; downY = y; moved = false
                movePts.clear(); movePts.add(x); movePts.add(y)
            }
            "move" -> {
                if (abs(x - downX) > threshold || abs(y - downY) > threshold) moved = true
                if (moved) {
                    val n = movePts.size
                    val far = n < 2 || hypot(x - movePts[n - 2], y - movePts[n - 1]) > screenW * 0.006f
                    if (far) {
                        movePts.add(x); movePts.add(y)
                        // 点太多会让手势注入卡顿：抽稀一半，保留首尾
                        if (movePts.size > 64) {
                            val slim = ArrayList<Float>(64)
                            var i = 0
                            while (i < movePts.size) {
                                slim.add(movePts[i]); if (i + 1 < movePts.size) slim.add(movePts[i + 1])
                                i += 4
                            }
                            if (slim.size >= 4) slim[slim.size - 2] = movePts[movePts.size - 2]
                            if (slim.size >= 3) slim[slim.size - 1] = movePts[movePts.size - 1]
                            movePts.clear(); movePts.addAll(slim)
                        }
                    }
                }
            }
            "up" -> {
                val ms = (200 - sens * 8).coerceAtLeast(60).toLong()
                if (moved) {
                    movePts.add(x); movePts.add(y)
                    // 拖得越久/越远，手势时间越长，播放器进度条跟得更准
                    val dur = (140 + movePts.size / 2 * 14).toLong().coerceIn(180L, 900L)
                    svc.swipe(movePts.toFloatArray(), maxOf(ms, dur))
                } else {
                    // 点击用按下的位置：拖动一点点再抬手时，别再点到别处
                    svc.tap(downX, downY)
                }
            }
        }
    }

    private fun handleKey(key: String) {
        val svc = ControlAccessibilityService.instance ?: return
        when (key) {
            "back" -> svc.global(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK)
            "home" -> svc.global(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_HOME)
            "recents" -> svc.global(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_RECENTS)
        }
    }

    // -------------------------------------------------------- 界面/悬浮控件入口
    fun isPaused(): Boolean = paused

    /** 暂停只是"不发画面和声音"，连接、心跳、编码器都留着，恢复时瞬间接上。 */
    fun setPaused(on: Boolean) {
        if (paused == on) return
        paused = on
        CastState.paused = on
        // 告诉电脑端：这是用户暂停，不是卡死，别触发"重启编码器"
        sendJsonBg(JSONObject().apply {
            put("t", "pause")
            put("on", on)
        })
        if (on) {
            audio?.stop()
            audio = null
            updateNotification("已暂停 · 在手机上点继续即可恢复")
            CastState.update("已暂停投屏", "电脑端停在最后一帧，点「继续投屏」接上", true)
        } else {
            if (audio == null) startAudio()
            updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
            CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps", true)
        }
    }

    fun togglePaused(): Boolean {
        setPaused(!paused)
        return paused
    }

    /** 用第二个虚拟显示抓一帧原尺寸画面存进相册，不动正在跑的编码器。 */
    fun captureScreenshot(onResult: (Boolean, String) -> Unit) {
        val proj = projection
        if (proj == null) {
            onResult(false, "先连上电脑再截图")
            return
        }
        ioExec.execute {
            var reader: android.media.ImageReader? = null
            var vd: android.hardware.display.VirtualDisplay? = null
            var image: android.media.Image? = null
            try {
                val w = screenW
                val h = screenH
                val r = android.media.ImageReader.newInstance(
                    w, h, android.graphics.PixelFormat.RGBA_8888, 3
                )
                reader = r
                vd = proj.createVirtualDisplay(
                    "shot",
                    w,
                    h,
                    resources.displayMetrics.densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    r.surface,
                    null,
                    null,
                )
                val deadline = SystemClock.elapsedRealtime() + 2200
                while (image == null && SystemClock.elapsedRealtime() < deadline) {
                    image = r.acquireLatestImage()
                    if (image == null) Thread.sleep(55)
                }
                val frame = image
                if (frame == null) {
                    onResult(false, "没抓到画面，稍后再试")
                    return@execute
                }
                val plane = frame.planes[0]
                val rowStride = plane.rowStride
                val bmp = android.graphics.Bitmap.createBitmap(w, h, android.graphics.Bitmap.Config.ARGB_8888)
                val dense = java.nio.ByteBuffer.allocateDirect(w * h * 4)
                val row = ByteArray(rowStride)
                val src = plane.buffer
                for (y in 0 until h) {
                    src.position(y * rowStride)
                    val n = minOf(rowStride, src.remaining())
                    src.get(row, 0, n)
                    dense.put(row, 0, minOf(n, w * 4))
                    if (n < w * 4) dense.put(ByteArray(w * 4 - n))
                }
                dense.rewind()
                bmp.copyPixelsFromBuffer(dense)
                val name = "MirrorDeck_" +
                    java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US)
                        .format(java.util.Date()) + ".png"
                val values = android.content.ContentValues().apply {
                    put(MediaStore.Images.Media.DISPLAY_NAME, name)
                    put(MediaStore.Images.Media.MIME_TYPE, "image/png")
                    put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/MirrorDeck")
                    put(MediaStore.Images.Media.IS_PENDING, 1)
                }
                val uri = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                    ?: throw IllegalStateException("相册不接收新文件")
                contentResolver.openOutputStream(uri)?.use {
                    bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)
                }
                values.clear()
                values.put(MediaStore.Images.Media.IS_PENDING, 0)
                contentResolver.update(uri, values, null, null)
                bmp.recycle()
                onResult(true, "已存到相册「MirrorDeck」")
            } catch (e: Exception) {
                Log.w(TAG, "screenshot failed", e)
                onResult(false, "截图失败：${e.message ?: e.javaClass.simpleName}")
            } finally {
                runCatching { image?.close() }
                runCatching { vd?.release() }
                runCatching { reader?.close() }
            }
        }
    }

    /** 手机 → 电脑传文件。传的时候视频让路，画面会稍微卡一点，但不会把连接挤断。 */
    fun sendFiles(uris: List<Uri>, onDone: (Int, String) -> Unit) {
        val client = net
        if (client == null || !isRunning) {
            onDone(0, "先连上电脑再发送")
            return
        }
        val sender = FileSender(this)
        val items = uris.map { sender.resolve(it) }
        Thread({
            transferring = true
            CastState.update("正在发送 ${items.size} 个文件…", "传文件时画面会稍微卡一点", true)
            var pct = -1
            val done = sender.send(client, items, { i, name, sent, total ->
                val p = if (total > 0) ((sent * 100) / total).toInt() else 0
                if (p != pct) {
                    pct = p
                    CastState.update("正在发送 $name", "$p% · 第 ${i + 1}/${items.size} 个", true)
                }
            }) { closing || net == null }
            transferring = false
            if (!closing) {
                CastState.update("已发送 $done 个文件", "电脑端「接收文件」里能看到", true)
            }
            onDone(done, if (done == 0) "一个都没发出去，检查电脑端是否还在配对页" else "")
        }, "cast-file-send").start()
    }

    /** 设置页改了画质参数：投屏中就重建编码器，没投屏就等下次生效。 */
    fun applyLocalPrefs() {
        val p = PhonePrefs.of(this)
        mainHandler.post {
            sidePx = p.sidePx()
            if (projection == null || encoder == null) {
                fps = p.fps
                bitrate = p.bitrateMbps * 1_000_000
                codecName = p.codec
                return@post
            }
            applyConfig(p.sidePx(), p.fps, p.bitrateMbps, p.codec)
        }
    }

    /** 触控灵敏度：电脑端每次拖动都换成手机屏坐标，手感全靠这里的阻尼。 */
    fun sensitivity(): Int = PhonePrefs.of(this).touchSensitivity

    // ------------------------------------------------------------------ 工具
    private fun measureScreen() {
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.maximumWindowMetrics.bounds
            screenW = b.width(); screenH = b.height()
        } else {
            val dm = android.util.DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            screenW = dm.widthPixels; screenH = dm.heightPixels
        }
        recomputeOutSize()
    }

    /** 按长边目标算编码尺寸；长边目标不变，横竖屏只是把宽高对调。 */
    private fun computeOutSize(): Pair<Int, Int> {
        val longEdge = maxOf(screenW, screenH).coerceAtLeast(1)
        val scale = if (sidePx > 0) min(1f, sidePx.toFloat() / longEdge) else 1f
        return ((screenW * scale).toInt() / 2 * 2).coerceAtLeast(2) to
            ((screenH * scale).toInt() / 2 * 2).coerceAtLeast(2)
    }

    private fun recomputeOutSize() {
        val (w, h) = computeOutSize()
        outW = w
        outH = h
    }

    // ------------------------------------------------------------ 转屏
    private fun startRotationWatch(mySession: Int) {
        if (displayListener != null) return
        val dm = getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        lastRotation = currentRotation(dm)
        val l = object : DisplayManager.DisplayListener {
            override fun onDisplayAdded(displayId: Int) {}
            override fun onDisplayRemoved(displayId: Int) {}
            override fun onDisplayChanged(displayId: Int) {
                if (displayId != android.view.Display.DEFAULT_DISPLAY) return
                val r = currentRotation(dm)
                if (r == lastRotation) return
                lastRotation = r
                onRotationChanged(mySession)
            }
        }
        runCatching { dm.registerDisplayListener(l, mainHandler) }
        displayListener = l
    }

    private fun stopRotationWatch() {
        val l = displayListener ?: return
        displayListener = null
        runCatching {
            (getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).unregisterDisplayListener(l)
        }
    }

    private fun currentRotation(dm: DisplayManager): Int = runCatching {
        dm.getDisplay(android.view.Display.DEFAULT_DISPLAY)?.rotation ?: -1
    }.getOrDefault(-1)

    /**
     * 转屏后虚拟显示还是老尺寸的话，系统会把横屏画面硬缩进竖屏画布（或者在机型上直接吐黑帧），
     * 电脑端看到的就是黑屏/被切掉一大块。这里把编码器和虚拟显示按新朝向重建一次。
     */
    private fun onRotationChanged(mySession: Int) {
        if (closing || session.get() != mySession) return
        if (projection == null || encoder == null) return
        // 用户转动过程中系统会连发几次回调，等它稳定下来再动，避免连开编码器
        rotateToken++
        val token = rotateToken
        mainHandler.postDelayed({
            if (closing || session.get() != mySession || projection == null || token != rotateToken) {
                return@postDelayed
            }
            val oldW = outW
            val oldH = outH
            measureScreen()
            val (w, h) = computeOutSize()
            // 注意先记住旧尺寸再 measureScreen()：它会顺手把 outW/outH 也算一遍
            if (w == oldW && h == oldH) return@postDelayed
            Log.i(TAG, "rotation changed -> ${w}x$h")
            stopVideo()
            outW = w
            outH = h
            // 先报新尺寸，再起编码器：电脑端要先按新宽高把 ffmpeg 拉起来，
            // 否则新朝向的头几帧会被当成旧尺寸解，画面上先花一下。
            sendJsonBg(JSONObject().apply {
                put("t", "start")
                put("w", outW)
                put("h", outH)
                put("codec", codecName)
            })
            mainHandler.postDelayed({
                if (closing || session.get() != mySession || projection == null) return@postDelayed
                startVideoForRotation(mySession, attempt = 1)
            }, 220)
        }, 450)
    }

    /**
     * 转屏后重建编码器。部分 ROM 在刚释放完上一个编码器时立刻再创建会失败，
     * 所以失败后隔一会儿再试一次，两次都不行才把原因告诉电脑。
     */
    private fun startVideoForRotation(mySession: Int, attempt: Int) {
        if (closing || session.get() != mySession || projection == null) return
        if (startVideo()) {
            updateNotification("正在投屏 $outW×$outH · ${codecName.uppercase()}")
            CastState.update("正在投屏", "$outW×$outH · ${codecName.uppercase()} · ${fps}fps")
            return
        }
        if (attempt >= 2) {
            failToPc("转屏后重建编码器失败：请在手机上重新扫码投屏")
            return
        }
        mainHandler.postDelayed({ startVideoForRotation(mySession, attempt + 1) }, 900)
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val mgr = getSystemService(NotificationManager::class.java)
            val ch = NotificationChannel(CHANNEL_ID, "投屏服务", NotificationManager.IMPORTANCE_LOW)
            ch.description = "保持投屏连接"
            mgr.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, CastService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("MirrorDeck · 正在投屏到电脑")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "停止", stop).build())
            .build()
    }

    private fun updateNotification(text: String) {
        val mgr = getSystemService(NotificationManager::class.java)
        mgr.notify(NOTIF_ID, buildNotification(text))
    }

    private fun notify(text: String) {
        Log.w(TAG, text)
        updateNotification(text)
    }

    /** 投屏期间不让 CPU 睡：屏幕关掉后网络与编码继续跑，视频不会断在半路。 */
    private fun acquireWakeLock() {
        if (wakeLock != null) return
        runCatching {
            val pm = getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
            val wl = pm.newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "yingchuang:cast")
            wl.setReferenceCounted(false)
            wl.acquire(6 * 60 * 60 * 1000L)
            wakeLock = wl
        }
    }

    private fun releaseWakeLock() {
        runCatching { wakeLock?.let { if (it.isHeld) it.release() } }
        wakeLock = null
    }

    /** 关闭当前会话：编码器、录屏、音频、连接全部收起。可重复调用。 */
    private fun teardown(notifyPc: Boolean) {
        if (closing) return
        closing = true
        paused = false
        transferring = false
        isRunning = false
        NotificationBridge.detach()
        session.incrementAndGet()
        pendingConfig = null
        audio?.stop(); audio = null
        stopVideo()
        if (notifyPc) {
            runCatching {
                ioExec.submit { runCatching { net?.sendJson(JSONObject().put("t", "bye")) } }
                    .get(400, java.util.concurrent.TimeUnit.MILLISECONDS)
            }
        }
        net?.close()
        net = null
        releaseWakeLock()
        restorePhoneVolume()
        stopRotationWatch()
        runCatching { projection?.stop() }
        projection = null
        heartbeat = null
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        unregisterLivePush()
        teardown(notifyPc = true)
        super.onDestroy()
    }
}

/** 手机端会话状态，供界面实时显示（服务线程写，主线程读）。 */
object CastState {
    @Volatile
    var status: String = "未连接"
        private set
    @Volatile
    var detail: String = "在电脑上打开「MirrorDeck」→「配对」，手机扫码或点「附近的电脑」"
        private set
    @Volatile
    var active: Boolean = false
        private set

    /** 首页三件套：分辨率、帧率、延迟。延迟是 ping 往返的一半，够用且真实。 */
    @Volatile
    var fps: Int = 0
        private set
    @Volatile
    var width: Int = 0
        private set
    @Volatile
    var height: Int = 0
        private set
    @Volatile
    var latencyMs: Int = -1

    /** 通知界面刷新指标（服务写、界面读）。 */
    fun setLatency(ms: Int) {
        latencyMs = ms
        metricsListener?.invoke()
    }

    @Volatile
    var paused: Boolean = false

    @Volatile
    var pcName: String = ""

    /** 一行小提示，界面顶部用胶囊展示几秒。 */
    @Volatile
    var notice: String = ""

    /** 主线程回调（状态文案）。 */
    var listener: ((String, String, Boolean) -> Unit)? = null

    /** 每秒的指标刷新，界面据此重画数字。 */
    var metricsListener: (() -> Unit)? = null

    fun update(s: String, d: String, a: Boolean = true) {
        status = s
        detail = d
        active = a
        listener?.invoke(s, d, a)
        metricsListener?.invoke()
    }

    fun metrics(fpsNow: Int, w: Int, h: Int, isPaused: Boolean) {
        fps = fpsNow
        width = w
        height = h
        paused = isPaused
        metricsListener?.invoke()
    }

    fun notice(text: String) {
        notice = text
        metricsListener?.invoke()
    }

    fun reset() = update("未连接", "在电脑上打开「MirrorDeck」→「配对」，手机扫码或点「附近的电脑」", false)
}

/** AudioPlaybackCapture → AAC(ADTS)，抓的是播放流，静音不影响。 */
private class AudioCapture(
    private val net: NetClient,
    private val projProvider: () -> MediaProjection?,
    /** 手机静音且用户关掉了"静音也出声"时，音频只读不发。 */
    private val allowed: () -> Boolean = { true },
) {
    private var record: AudioRecord? = null
    private var encoder: MediaCodec? = null
    private val running = AtomicBoolean(false)
    private var thread: Thread? = null

    fun start() {
        val proj = projProvider() ?: return
        try {
            val config = AudioPlaybackCaptureConfiguration.Builder(proj)
                .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                .addMatchingUsage(AudioAttributes.USAGE_GAME)
                .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                .build()
            val format = AudioFormat.Builder()
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setSampleRate(48000)
                .setChannelMask(AudioFormat.CHANNEL_IN_STEREO)
                .build()
            val minBuf = AudioRecord.getMinBufferSize(
                48000, AudioFormat.CHANNEL_IN_STEREO, AudioFormat.ENCODING_PCM_16BIT
            ).coerceAtLeast(8192)
            record = AudioRecord.Builder()
                .setAudioFormat(format)
                .setBufferSizeInBytes(minBuf * 2)
                .setAudioPlaybackCaptureConfig(config)
                .build()
            val fmt = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, 48000, 2).apply {
                setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC)
                setInteger(MediaFormat.KEY_BIT_RATE, 128000)
                setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16384)
            }
            encoder = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
            encoder?.configure(fmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            encoder?.start()
            record?.startRecording()
            if (record?.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                Log.w("AudioCapture", "record not started, state=${record?.recordingState}")
            }
        } catch (e: Exception) {
            Log.w("AudioCapture", "start failed", e)
            return
        }
        running.set(true)
        thread = Thread({ pump() }, "audio-pump").apply { isDaemon = true; start() }
    }

    private fun pump() {
        val pcm = ByteArray(4096)
        val info = MediaCodec.BufferInfo()
        val enc = encoder ?: return
        while (running.get()) {
            val n = try {
                record?.read(pcm, 0, pcm.size) ?: -1
            } catch (e: Exception) {
                -1
            }
            if (n <= 0) continue
            if (!allowed()) continue
            try {
                val inIndex = enc.dequeueInputBuffer(10_000)
                if (inIndex >= 0) {
                    val buf = enc.getInputBuffer(inIndex) ?: continue
                    buf.clear()
                    buf.put(pcm, 0, n)
                    enc.queueInputBuffer(inIndex, 0, n, System.nanoTime() / 1000, 0)
                }
                while (true) {
                    val outIndex = enc.dequeueOutputBuffer(info, 0)
                    if (outIndex < 0) break
                    val outBuf = enc.getOutputBuffer(outIndex)
                    if (outBuf != null && info.size > 0) {
                        val frame = ByteArray(info.size + 7)
                        outBuf.position(info.offset)
                        outBuf.get(frame, 7, info.size)
                        writeAdts(frame, info.size)
                        net.sendAudio(frame, 0, info.size + 7)
                    }
                    enc.releaseOutputBuffer(outIndex, false)
                }
            } catch (e: Exception) {
                Log.w("AudioCapture", "pump error", e)
                break
            }
        }
    }

    /** 补一个 7 字节 ADTS 头，PC 端 ffmpeg 才能按 aac 解。 */
    private fun writeAdts(buf: ByteArray, payloadLen: Int) {
        val frameLen = payloadLen + 7
        buf[0] = 0xFF.toByte()
        buf[1] = 0xF1.toByte()
        buf[2] = ((1 shl 6) or (3 shl 2) or (0)).toByte() // AAC-LC, 48kHz, 双声道高位
        buf[3] = (((2 and 3) shl 6) or ((frameLen shr 11) and 0x03)).toByte()
        buf[4] = ((frameLen shr 3) and 0xFF).toByte()
        buf[5] = (((frameLen and 0x07) shl 5) or 0x1F).toByte()
        buf[6] = 0xFC.toByte()
    }

    fun stop() {
        running.set(false)
        thread?.join(400)
        thread = null
        runCatching { record?.stop() }
        runCatching { record?.release() }
        record = null
        runCatching { encoder?.stop() }
        runCatching { encoder?.release() }
        encoder = null
    }
}
