package com.yingchuang.cast

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * 首次设置：五屏引导，结构和参考项目的手机端一致。
 *
 * 欢迎 → 权限（7 项逐条授予）→ 与电脑配对 → 权限级别 → 设置完成。
 * 整块盖在主界面上，走完或跳过写 onboarded 标记；「我的 → 首次设置」可以重看。
 */
class OnboardingOverlay(private val act: MainActivity) : LinearLayout(act) {

    private val steps = 5
    private var step = 0
    private var permIndex = 0

    private val segmentBar = LinearLayout(act)
    private val body = LinearLayout(act)
    private val scroller = ScrollView(act)
    private val footer = LinearLayout(act)

    private data class Perm(
        val title: String,
        val desc: String,
        val note: String,
        val granted: () -> Boolean,
        val ask: () -> Unit,
    )

    init {
        orientation = VERTICAL
        setBackgroundColor(Ui.BG)
        isClickable = true

        addView(buildTopBar(), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))

        body.orientation = VERTICAL
        body.setPadding(dp(20), dp(6), dp(20), dp(10))
        scroller.isFillViewport = true
        scroller.overScrollMode = View.OVER_SCROLL_NEVER
        scroller.addView(body, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))
        addView(scroller, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))

        footer.orientation = HORIZONTAL
        footer.gravity = Gravity.CENTER_VERTICAL
        footer.setPadding(dp(20), dp(10), dp(20), dp(18))
        addView(footer, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))

        render()
    }

    // ------------------------------------------------------------------ 顶栏
    private fun buildTopBar(): View {
        val row = LinearLayout(act).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(20), dp(18), dp(12), dp(6))
        }
        segmentBar.orientation = HORIZONTAL
        segmentBar.gravity = Gravity.CENTER_VERTICAL
        for (i in 0 until steps) {
            val seg = View(act)
            segmentBar.addView(seg, LinearLayout.LayoutParams(0, dp(4), 1f).apply {
                rightMargin = if (i == steps - 1) 0 else dp(6)
            })
        }
        row.addView(segmentBar, LinearLayout.LayoutParams(0, dp(4), 1f))
        val skip = Ui.text(act, "跳过设置", 13.5f, Ui.TEXT2).apply {
            setPadding(dp(14), dp(8), dp(6), dp(8))
            isClickable = true
            setOnClickListener { finish() }
        }
        row.addView(skip)
        return row
    }

    private fun paintSegments() {
        for (i in 0 until segmentBar.childCount) {
            val on = i <= step
            segmentBar.getChildAt(i).background =
                Ui.ink(act, if (on) Ui.ACCENT else 0xFF28303B.toInt(), 2f)
        }
    }

    // ------------------------------------------------------------------ 渲染
    private fun render() {
        paintSegments()
        body.removeAllViews()
        when (step) {
            0 -> pageWelcome()
            1 -> pagePermissions()
            2 -> pagePairing()
            3 -> pageLevels()
            else -> pageDone()
        }
        paintFooter()
        scroller.post { scroller.scrollTo(0, 0) }
    }

    /** 权限页/级别页的状态可能被系统设置改掉，回来时重画一次。 */
    fun refreshPermissions() {
        when (step) {
            1, 3, 4 -> render()
        }
    }

    /** 返回键：先退一步，第一步再按就关掉整套引导。 */
    fun back() {
        if (step > 0) {
            step -= 1
            render()
        } else {
            finish()
        }
    }

    // ------------------------------------------------------------------ 页脚
    private fun paintFooter() {
        footer.removeAllViews()
        if (step > 0) {
            footer.addView(
                pill("返回", primary = false, stroke = true) { step -= 1; render() },
                LinearLayout.LayoutParams(dp(94), dp(46)),
            )
        }
        footer.addView(View(act), LinearLayout.LayoutParams(0, 1, 1f))
        when (step) {
            0 -> footer.addView(
                pill("开始使用", true) { step = 1; render() },
                LinearLayout.LayoutParams(dp(132), dp(48)),
            )
            1 -> footer.addView(
                pill("继续", true) { step = 2; render() },
                LinearLayout.LayoutParams(dp(108), dp(48)),
            )
            2 -> footer.addView(
                pill("稍后配对", true) { step = 3; render() },
                LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(48)),
            )
            3 -> footer.addView(
                pill("继续", true) { step = 4; render() },
                LinearLayout.LayoutParams(dp(108), dp(48)),
            )
            else -> {
                footer.addView(
                    pill("打开功能指南", false) {
                        finish()
                        act.openPage("mine")
                        (act.page("mine") as? MinePage)?.showGuide()
                    },
                    LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(46)).apply {
                        rightMargin = dp(8)
                    },
                )
                footer.addView(
                    pill("完成", true) { finish() },
                    LinearLayout.LayoutParams(dp(104), dp(48)),
                )
            }
        }
    }

    // ------------------------------------------------------------------ 1 欢迎
    private fun pageWelcome() {
        body.addView(HexArt(act, 0), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(126)
        ))
        body.addView(heading("连接手机与电脑"), top(18))
        body.addView(
            para("通知、短信、相册、文件、媒体控制和屏幕，与你的电脑共享。"),
            top(8),
        )

        body.addView(Ui.text(act, "设计即隐私", 14.5f, Ui.TEXT, true), top(22))
        val items = listOf(
            "局域网直连" to "画面、声音和文件只在你的手机和电脑之间走，不经过任何服务器。",
            "不需要账号" to "配对码只在这台手机和这台电脑之间用一次，不注册、不上传。",
            "权限逐项可控" to "短信、相册、通知都可以单独关掉，之后随时能在设置里改。",
        )
        items.forEachIndexed { i, (t, s) ->
            if (i > 0) body.addView(divider(), top(2))
            body.addView(
                LinearLayout(act).apply {
                    orientation = VERTICAL
                    setPadding(0, dp(12), 0, dp(4))
                    addView(Ui.text(act, t, 15f, Ui.TEXT, true))
                    addView(Ui.caption(act, s, 12.5f, Ui.TEXT3).apply {
                        setPadding(0, dp(4), 0, 0)
                        setLineSpacing(dp(3).toFloat(), 1f)
                    })
                },
                top(10),
            )
        }
    }

    // ------------------------------------------------------------------ 2 权限
    private fun pagePermissions() {
        val all = permissions()
        val grantedCount = all.count { it.granted() }

        body.addView(HexArt(act, 1), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(112)
        ))
        body.addView(
            LinearLayout(act).apply {
                orientation = HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                addView(heading("权限"), LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                addView(chip("已授予 $grantedCount / ${all.size}"))
            },
            top(14),
        )
        body.addView(para("只授予你用到的权限。之后可在设置中更改任何权限。"), top(8))

        // 七个圆点：当前选中填琥珀色
        val dots = LinearLayout(act).apply { orientation = HORIZONTAL }
        for (i in all.indices) {
            val on = i == permIndex
            dots.addView(
                Ui.text(act, "${i + 1}", 13f, if (on) Ui.ACCENT_INK else Ui.TEXT3, on).apply {
                    gravity = Gravity.CENTER
                    background = Ui.ink(
                        act,
                        if (on) Ui.ACCENT else 0xFF1B222C.toInt(),
                        19f,
                    )
                    isClickable = true
                    setOnClickListener { permIndex = i; render() }
                },
                LinearLayout.LayoutParams(dp(34), dp(34)).apply {
                    rightMargin = dp(5)
                },
            )
        }
        body.addView(dots, top(18))

        val perm = all[permIndex]
        body.addView(
            LinearLayout(act).apply {
                orientation = HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(14), 0, dp(4))
                addView(
                    Ui.text(act, "第 ${permIndex + 1} 项权限，共 ${all.size} 项", 12.5f, Ui.TEXT3),
                    LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f),
                )
                addView(
                    chip(if (perm.granted()) "已授予" else "未授予",
                        if (perm.granted()) Ui.OK else Ui.TEXT3),
                )
            },
            top(6),
        )
        body.addView(divider(), top(10))
        body.addView(Ui.text(act, perm.title, 20f, Ui.TEXT, true), top(14))
        body.addView(para(perm.desc), top(8))
        body.addView(Ui.caption(act, perm.note, 12f, Ui.TEXT3).apply {
            setLineSpacing(dp(3).toFloat(), 1f)
        }, top(8))

        val row = LinearLayout(act).apply { orientation = HORIZONTAL }
        val grant = pill(if (perm.granted()) "已授予" else "授予", true) {
            if (!perm.granted()) perm.ask()
        }
        grant.isEnabled = !perm.granted()
        if (perm.granted()) {
            grant.alpha = 0.45f
        }
        row.addView(grant, LinearLayout.LayoutParams(0, dp(48), 1f))
        row.addView(
            pill("下一步", false) {
                permIndex = (permIndex + 1) % all.size
                render()
            },
            LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(10) },
        )
        body.addView(row, top(14))
    }

    // ------------------------------------------------------------------ 3 配对
    private fun pagePairing() {
        body.addView(HexArt(act, 2), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(118)
        ))
        body.addView(heading("与电脑配对"), top(16))
        body.addView(para("在你的电脑上打开 MirrorDeck。扫描其二维码或在下方选择你的电脑。"), top(8))

        body.addView(
            pill("扫描二维码", true) {
                finish()
                act.startScan()
            },
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(50)).apply {
                topMargin = dp(18)
            },
        )

        body.addView(divider(), top(20))
        body.addView(sectionTitle("附近的电脑"), top(14))
        val list = LinearLayout(act).apply { orientation = VERTICAL }
        body.addView(list, top(8))
        loadNearby(list)

        body.addView(divider(), top(16))
        body.addView(sectionTitle("USB 自动配对"), top(14))
        body.addView(Ui.caption(
            act,
            "在电脑上点「连接设备」，手机打开 USB 调试即可直接连上，不用扫码。",
            12f, Ui.TEXT3,
        ).apply { setLineSpacing(dp(3).toFloat(), 1f) }, top(6))
    }

    private fun loadNearby(host: LinearLayout) {
        host.removeAllViews()
        host.addView(
            LinearLayout(act).apply {
                orientation = HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(10), 0, dp(10))
                addView(WifiSpinner(act))
                addView(Ui.caption(act, "正在查找同一网络里的电脑…", 12f, Ui.TEXT3).apply {
                    setPadding(dp(10), 0, 0, 0)
                })
            },
        )
        Thread({
            val found = LanDiscovery.find(act, "", 2200L).beacons
            act.runOnUiThread {
                if (!isAttachedToWindow) return@runOnUiThread
                host.removeAllViews()
                if (found.isEmpty()) {
                    host.addView(Ui.caption(act, "没有找到电脑。确认电脑开着「配对」页、手机和电脑在同一个 Wi-Fi。",
                        12f, Ui.TEXT3,
                    ).apply {
                        setPadding(0, dp(8), 0, dp(6))
                        setLineSpacing(dp(3).toFloat(), 1f)
                    })
                    return@runOnUiThread
                }
                found.take(3).forEachIndexed { i, b ->
                    host.addView(nearbyRow(b))
                    if (i != minOf(found.size, 3) - 1) host.addView(divider(), top(2))
                }
            }
        }, "onboarding-discovery").start()
    }

    private fun nearbyRow(b: PcBeacon): LinearLayout =
        LinearLayout(act).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(12), 0, dp(12))
            val col = LinearLayout(act).apply { orientation = VERTICAL }
            col.addView(Ui.text(act, b.name, 14.5f, Ui.TEXT, true))
            col.addView(Ui.caption(act, "点按以在本地网络中配对", 11.5f, Ui.TEXT3).apply {
                setPadding(0, dp(3), 0, 0)
            })
            addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(
                Ui.text(act, "配对", 13f, Ui.ACCENT, true).apply {
                    gravity = Gravity.CENTER
                    background = Ui.ink(act, 0xFF2C2517.toInt(), 18f, 1, 0xFF453722.toInt())
                    setPadding(dp(18), dp(8), dp(18), dp(8))
                    isClickable = true
                    setOnClickListener {
                        finish()
                        act.connectToBeacon(b)
                    }
                },
            )
        }

    // ------------------------------------------------------------------ 4 权限级别
    private fun pageLevels() {
        body.addView(HexArt(act, 3), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(118)
        ))
        body.addView(
            LinearLayout(act).apply {
                orientation = HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                addView(heading("权限级别"), LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                addView(chip("当前：标准"))
            },
            top(16),
        )
        body.addView(para("选择你的电脑对此手机拥有多少控制权。"), top(8))

        levelBlock(
            "标准", "默认安装", "已启用", Ui.OK,
            "通知、短信、相册、文件、媒体控制和投屏。",
            null,
        )
        body.addView(divider(), top(4))

        val a11y = accessibilityOn()
        levelBlock(
            "Assist", "无障碍服务", if (a11y) "已启用" else "可用", if (a11y) Ui.OK else Ui.TEXT3,
            "在投屏期间增加从电脑进行鼠标和键盘控制。",
            if (a11y) null else "开启" to { openAccessibility() },
        )
        body.addView(divider(), top(4))

        val overlay = Settings.canDrawOverlays(act)
        levelBlock(
            "悬浮控件", "可选", if (overlay) "已开启" else "可选", if (overlay) Ui.OK else Ui.TEXT3,
            "投屏时在手机上显示一个小控件，随时暂停、截图、结束投屏。",
            if (overlay) null else "开启" to { openOverlay() },
        )
    }

    private fun levelBlock(
        name: String,
        sub: String,
        tagText: String,
        tagColor: Int,
        desc: String,
        action: Pair<String, () -> Unit>?,
    ) {
        body.addView(
            LinearLayout(act).apply {
                orientation = HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(16), 0, dp(2))
                val col = LinearLayout(act).apply { orientation = VERTICAL }
                col.addView(Ui.text(act, name, 17f, Ui.TEXT, true))
                col.addView(Ui.text(act, sub, 12.5f, Ui.TEXT2).apply {
                    setPadding(0, dp(3), 0, 0)
                })
                addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                addView(chip(tagText, tagColor))
            },
            top(10),
        )
        body.addView(para(desc, 12.5f, Ui.TEXT3), top(8))
        if (action != null) {
            body.addView(
                pill(action.first, false) { action.second() },
                LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(44)).apply {
                    topMargin = dp(10)
                },
            )
        }
    }

    // ------------------------------------------------------------------ 5 完成
    private fun pageDone() {
        body.addView(HexArt(act, 4), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, dp(126)
        ))
        body.addView(heading("设置完成"), top(16))
        body.addView(para("MirrorDeck 已就绪。可随时从「我的 → 首次设置」重新打开此引导。"), top(8))

        body.addView(sectionTitle("你的设置"), top(22))
        val devices = PhonePrefs.of(act).devices()
        doneRow(
            "已配对电脑",
            if (devices.isEmpty()) "暂无 · 可随时在首页配对"
            else devices.take(2).joinToString("、") { it.name } +
                if (devices.size > 2) " 等 ${devices.size} 台" else "",
        )
        body.addView(divider())
        doneRow("权限级别", "标准")
        body.addView(divider())
        val all = permissions()
        doneRow("权限", "已授予 ${all.count { it.granted() }} / ${all.size} 项")

        body.addView(sectionTitle("先试试"), top(20))
        body.addView(Ui.caption(
            act,
            "1. 在电脑上打开 MirrorDeck → 配对，手机扫码就能开始投屏。\n" +
                "2. 投屏后拉下通知栏，或用悬浮控件暂停、截图、结束。",
            12.5f, Ui.TEXT3,
        ).apply { setLineSpacing(dp(4).toFloat(), 1f) }, top(8))
    }

    private fun doneRow(title: String, value: String) {
        body.addView(
            LinearLayout(act).apply {
                orientation = VERTICAL
                setPadding(0, dp(12), 0, dp(12))
                addView(Ui.text(act, title, 14f, Ui.TEXT, true))
                addView(Ui.caption(act, value, 12f, Ui.TEXT3).apply {
                    setPadding(0, dp(4), 0, 0)
                    setLineSpacing(dp(3).toFloat(), 1f)
                })
            },
        )
    }

    // ------------------------------------------------------------------ 权限清单
    private fun permissions(): List<Perm> = listOf(
        Perm(
            "通知", "在电脑上查看、忽略和回复手机通知，并控制媒体播放。",
            "Android 需要通知权限，App 才能弹出投屏状态。",
            { notificationsOn() },
            {
                if (Build.VERSION.SDK_INT >= 33) {
                    act.requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 21)
                }
            },
        ),
        Perm(
            "通知使用权", "读取手机通知并推送到电脑，同时同步播放进度和暂停状态。",
            "在系统列表里勾选 MirrorDeck；部分机型叫「通知使用权」或「通知读取权限」。",
            { listenerOn() },
            { openNotificationListener() },
        ),
        Perm(
            "短信", "在电脑上查看和回复短信。",
            "需要短信读取权限；不给也不影响投屏。",
            { granted(Manifest.permission.READ_SMS) },
            {
                act.requestPermissions(
                    arrayOf(Manifest.permission.READ_SMS, Manifest.permission.RECEIVE_SMS), 22
                )
            },
        ),
        Perm(
            "相册", "在电脑上翻看手机相册、把照片存到电脑。",
            "需要照片访问权限；只读取你选中的内容。",
            { granted(mediaPermission()) },
            { act.requestPermissions(arrayOf(mediaPermission()), 23) },
        ),
        Perm(
            "无障碍服务", "在投屏时从电脑点按、返回、回主页。",
            "在系统的「无障碍 → 已安装的服务」里开启 MirrorDeck。",
            { accessibilityOn() },
            { openAccessibility() },
        ),
        Perm(
            "悬浮控件", "投屏时在手机上显示一个小控件，随时暂停、截图、结束。",
            "需要悬浮窗权限，在系统设置里允许「显示在其他应用上层」。",
            { Settings.canDrawOverlays(act) },
            { openOverlay() },
        ),
        Perm(
            "电池优化", "让投屏在后台不被系统清掉，锁屏后也能继续。",
            "把 MirrorDeck 加入「不优化」名单。",
            { batteryOk() },
            { openBattery() },
        ),
    )

    private fun mediaPermission(): String =
        if (Build.VERSION.SDK_INT >= 33) Manifest.permission.READ_MEDIA_IMAGES
        else Manifest.permission.READ_EXTERNAL_STORAGE

    private fun granted(p: String): Boolean =
        act.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    private fun notificationsOn(): Boolean =
        if (Build.VERSION.SDK_INT >= 33) granted(Manifest.permission.POST_NOTIFICATIONS) else true

    private fun listenerOn(): Boolean = runCatching {
        val on = Settings.Secure.getString(
            act.contentResolver, "enabled_notification_listeners"
        ) ?: ""
        on.split(':').any { it.startsWith(act.packageName) }
    }.getOrDefault(false)

    private fun accessibilityOn(): Boolean = runCatching {
        val on = Settings.Secure.getString(
            act.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        ) ?: ""
        on.split(':').any { it.startsWith(act.packageName) }
    }.getOrDefault(false)

    private fun batteryOk(): Boolean = runCatching {
        val pm = act.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
        pm.isIgnoringBatteryOptimizations(act.packageName)
    }.getOrDefault(false)

    private fun openNotificationListener() {
        runCatching {
            act.startActivity(Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS"))
        }.onFailure { openAppDetail() }
    }

    private fun openAccessibility() {
        runCatching { act.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            .onFailure { act.toast("请手动进入「设置 → 无障碍」") }
    }

    private fun openOverlay() {
        runCatching {
            act.startActivity(
                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${act.packageName}"))
            )
        }.onFailure { openAppDetail() }
    }

    private fun openBattery() {
        runCatching {
            act.startActivity(
                Intent(
                    Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:${act.packageName}"),
                )
            )
        }.onFailure {
            runCatching { act.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) }
        }
    }

    private fun openAppDetail() {
        runCatching {
            act.startActivity(
                Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${act.packageName}"))
            )
        }.onFailure { act.toast("打开系统设置失败") }
    }

    // ------------------------------------------------------------------ 小零件
    private fun finish() {
        act.closeOnboarding()
    }

    private fun dp(v: Int): Int = Ui.dp(act, v)

    private fun top(v: Int) = LinearLayout.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
    ).apply { topMargin = dp(v) }

    private fun heading(s: String): TextView =
        Ui.text(act, s, 25f, Ui.TEXT, true).apply { letterSpacing = 0f }

    private fun para(s: String, size: Float = 14f, color: Int = Ui.TEXT2): TextView =
        Ui.text(act, s, size, color).apply {
            setLineSpacing(dp(4).toFloat(), 1f)
        }

    private fun sectionTitle(s: String): TextView =
        Ui.text(act, s, 14.5f, Ui.TEXT, true)

    /** 1dp 的分隔线：显式给高度，否则 View 量出来是 0，线就看不见了。 */
    private fun divider(): View = View(act).apply {
        setBackgroundColor(0x1FFFFFFF)
        minimumHeight = dp(1)
    }

    private fun chip(s: String, color: Int = Ui.TEXT2): TextView =
        Ui.text(act, s, 11.5f, color, true).apply {
            background = Ui.ink(act, 0xFF1B222C.toInt(), 14f)
            setPadding(dp(11), dp(5), dp(11), dp(5))
        }

    private fun pill(
        label: String,
        primary: Boolean,
        stroke: Boolean = false,
        onClick: () -> Unit,
    ): TextView = Ui.text(act, label, 14.5f, if (primary) Ui.ACCENT_INK else Ui.TEXT, true).apply {
        gravity = Gravity.CENTER
        background = when {
            primary -> Ui.ink(act, Ui.ACCENT, 24f)
            stroke -> Ui.ink(act, 0x00161B22, 23f, 1, 0xFF39424F.toInt())
            else -> Ui.ink(act, 0xFF20272F.toInt(), 23f)
        }
        setPadding(dp(18), 0, dp(18), 0)
        isClickable = true
        isFocusable = true
        setOnClickListener { onClick() }
    }

    // ------------------------------------------------------------------ 转圈
    private class WifiSpinner(ctx: Context) : View(ctx) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = Ui.dp(ctx, 1.8f).toFloat()
            strokeCap = Paint.Cap.ROUND
            color = Ui.TEXT2
        }
        private var angle = 0f
        private val rect = RectF()

        init {
            layoutParams = LinearLayout.LayoutParams(Ui.dp(ctx, 15), Ui.dp(ctx, 15))
        }

        override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
            setMeasuredDimension(Ui.dp(context, 15), Ui.dp(context, 15))
        }

        override fun onDraw(canvas: Canvas) {
            val s = width / 2f
            rect.set(s * 0.18f, s * 0.18f, width - s * 0.18f, height - s * 0.18f)
            canvas.drawArc(rect, angle, 100f, false, paint)
            angle -= 9f
            postInvalidateOnAnimation()
        }
    }
}

/**
 * 引导里的蜂窝插画：左边一簇六边形，右边按步骤画不同的图形。
 * 全部用 Canvas 画，不引位图。
 */
private class HexArt(ctx: Context, private val step: Int) : View(ctx) {
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = Ui.dp(ctx, 1.4f).toFloat()
        strokeJoin = Paint.Join.ROUND
        strokeCap = Paint.Cap.ROUND
        color = 0xFF39424F.toInt()
    }
    private val r = Ui.dp(ctx, 17).toFloat()

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(MeasureSpec.getSize(widthMeasureSpec), Ui.dp(context, 126))
    }

    override fun onDraw(canvas: Canvas) {
        val cy = height / 2f
        val leftX = width * 0.30f
        val rightX = width * 0.72f

        line.color = 0xFF262E39.toInt()
        canvas.drawLine(width * 0.5f, dp(16f), width * 0.5f, height - dp(16f), line)

        // 左边：七宫格蜂窝，中心那格点亮
        val d = r * 1.75f
        for (i in 0 until 6) {
            val a = Math.toRadians(30.0 + i * 60.0)
            drawHex(canvas, leftX + (Math.cos(a) * d).toFloat(), cy + (Math.sin(a) * d).toFloat(),
                0xFF171D25.toInt(), 0xFF2A323D.toInt())
        }
        drawHex(canvas, leftX, cy, 0xFF2C2517.toInt(), Ui.ACCENT)
        if (step == 2) drawPhone(canvas, leftX, cy, Ui.ACCENT, 0.8f)
        else if (step >= 3) drawCheck(canvas, leftX, cy, Ui.ACCENT)
        else drawDot(canvas, leftX, cy, Ui.ACCENT)

        // 右边：每一步的示意图
        when (step) {
            0 -> {
                val gap = r * 2.2f
                drawHex(canvas, rightX - gap, cy, 0xFF1A212B.toInt(), 0xFF4A5563.toInt())
                drawPhone(canvas, rightX - gap, cy, 0xFFB9C2CF.toInt(), 0.85f)
                line.color = 0xFF3A4553.toInt()
                canvas.drawLine(rightX - gap + r, cy, rightX + gap - r, cy, line)
                fill.color = Ui.ACCENT
                canvas.drawCircle(rightX, cy, dp(2.4f), fill)
                drawHex(canvas, rightX + gap, cy, 0xFF1A212B.toInt(), 0xFF4A5563.toInt())
                drawMonitor(canvas, rightX + gap, cy, 0xFFB9C2CF.toInt())
            }
            1 -> {
                drawHex(canvas, rightX, cy, 0xFF1A212B.toInt(), Ui.ACCENT)
                drawShield(canvas, rightX, cy, Ui.ACCENT)
                drawHex(canvas, rightX - r * 2.4f, cy - r * 0.9f, 0xFF171D25.toInt(), 0xFF303A46.toInt())
                drawCheck(canvas, rightX - r * 2.4f, cy - r * 0.9f, 0xFF7E8896.toInt())
                drawHex(canvas, rightX + r * 2.4f, cy + r * 0.9f, 0xFF171D25.toInt(), 0xFF303A46.toInt())
                drawCheck(canvas, rightX + r * 2.4f, cy + r * 0.9f, 0xFF7E8896.toInt())
            }
            2 -> {
                val gap = r * 2.3f
                drawHex(canvas, rightX - gap, cy, 0xFF1A212B.toInt(), Ui.ACCENT)
                drawPhone(canvas, rightX - gap, cy, Ui.ACCENT, 0.9f)
                line.color = 0xFF3A4553.toInt()
                canvas.drawLine(rightX - gap + r, cy, rightX + gap - r, cy, line)
                drawHex(canvas, rightX + gap, cy, 0xFF171D25.toInt(), 0xFF303A46.toInt())
                drawMonitor(canvas, rightX + gap, cy, 0xFF7E8896.toInt())
            }
            3 -> {
                val gap = r * 2.1f
                drawHex(canvas, rightX - gap, cy, 0xFF1A212B.toInt(), Ui.ACCENT)
                line.color = Ui.ACCENT
                canvas.drawLine(rightX - gap - dp(6f), cy, rightX - gap + dp(6f), cy, line)
                drawHex(canvas, rightX, cy, 0xFF171D25.toInt(), 0xFF303A46.toInt())
                line.color = 0xFF7E8896.toInt()
                canvas.drawLine(rightX - dp(6f), cy - dp(3f), rightX + dp(6f), cy - dp(3f), line)
                canvas.drawLine(rightX - dp(6f), cy + dp(3f), rightX + dp(6f), cy + dp(3f), line)
                drawHex(canvas, rightX + gap, cy, 0xFF171D25.toInt(), 0xFF303A46.toInt())
                canvas.drawLine(rightX + gap - dp(5f), cy - dp(4f), rightX + gap + dp(5f), cy - dp(4f), line)
                canvas.drawLine(rightX + gap - dp(5f), cy, rightX + gap + dp(5f), cy, line)
                canvas.drawLine(rightX + gap - dp(5f), cy + dp(4f), rightX + gap + dp(5f), cy + dp(4f), line)
            }
            else -> {
                drawHex(canvas, rightX, cy, 0xFF2C2517.toInt(), Ui.ACCENT, 1.9f)
                drawCheck(canvas, rightX, cy, Ui.ACCENT, 1.9f)
            }
        }
    }

    private fun dp(v: Float): Float = v * resources.displayMetrics.density

    private fun drawHex(canvas: Canvas, cx: Float, cy: Float, fillColor: Int, strokeColor: Int, stroke: Float = 1.4f) {
        val p = Path()
        for (i in 0 until 6) {
            val a = Math.toRadians(90.0 + i * 60.0)
            val x = cx + (Math.cos(a) * r).toFloat()
            val y = cy + (Math.sin(a) * r).toFloat()
            if (i == 0) p.moveTo(x, y) else p.lineTo(x, y)
        }
        p.close()
        fill.color = fillColor
        canvas.drawPath(p, fill)
        line.color = strokeColor
        line.strokeWidth = dp(stroke)
        canvas.drawPath(p, line)
    }

    private fun drawPhone(canvas: Canvas, cx: Float, cy: Float, color: Int, scale: Float) {
        line.color = color
        line.strokeWidth = dp(1.5f * scale)
        val w = r * 0.62f
        val h = r * 0.98f
        canvas.drawRoundRect(RectF(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), dp(2.2f), dp(2.2f), line)
    }

    private fun drawMonitor(canvas: Canvas, cx: Float, cy: Float, color: Int) {
        line.color = color
        line.strokeWidth = dp(1.5f)
        val w = r * 1.0f
        val h = r * 0.7f
        canvas.drawRoundRect(RectF(cx - w / 2, cy - h / 2 - dp(2f), cx + w / 2, cy + h / 2 - dp(2f)), dp(2f), dp(2f), line)
        canvas.drawLine(cx, cy + h / 2 - dp(2f), cx, cy + h / 2 + dp(2f), line)
        canvas.drawLine(cx - dp(4f), cy + h / 2 + dp(2f), cx + dp(4f), cy + h / 2 + dp(2f), line)
    }

    private fun drawShield(canvas: Canvas, cx: Float, cy: Float, color: Int) {
        line.color = color
        line.strokeWidth = dp(1.5f)
        val p = Path()
        p.moveTo(cx, cy - r * 0.55f)
        p.lineTo(cx + r * 0.45f, cy - r * 0.3f)
        p.lineTo(cx + r * 0.38f, cy + r * 0.25f)
        p.cubicTo(cx + r * 0.25f, cy + r * 0.5f, cx, cy + r * 0.62f, cx, cy + r * 0.62f)
        p.cubicTo(cx, cy + r * 0.62f, cx - r * 0.25f, cy + r * 0.5f, cx - r * 0.38f, cy + r * 0.25f)
        p.lineTo(cx - r * 0.45f, cy - r * 0.3f)
        p.close()
        canvas.drawPath(p, line)
    }

    private fun drawCheck(canvas: Canvas, cx: Float, cy: Float, color: Int, width: Float = 1.6f) {
        line.color = color
        line.strokeWidth = dp(width)
        val p = Path()
        p.moveTo(cx - r * 0.34f, cy)
        p.lineTo(cx - r * 0.08f, cy + r * 0.26f)
        p.lineTo(cx + r * 0.38f, cy - r * 0.28f)
        canvas.drawPath(p, line)
    }

    private fun drawDot(canvas: Canvas, cx: Float, cy: Float, color: Int) {
        fill.color = color
        canvas.drawCircle(cx, cy, dp(2.2f), fill)
    }
}


