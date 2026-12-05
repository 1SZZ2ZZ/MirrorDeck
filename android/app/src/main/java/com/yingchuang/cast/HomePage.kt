package com.yingchuang.cast

import android.accessibilityservice.AccessibilityServiceInfo
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.BatteryManager
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.accessibility.AccessibilityManager
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.widget.SwitchCompat

/** 首页：连接、附近电脑、快捷操作、权限提醒。 */
class HomePage(act: MainActivity) : TabPage(act) {

    private lateinit var statusChip: TextView
    private lateinit var dot: View
    private lateinit var stateTitle: TextView
    private lateinit var stateSub: TextView
    private lateinit var metricsRow: LinearLayout
    private lateinit var resValue: TextView
    private lateinit var fpsValue: TextView
    private lateinit var latValue: TextView
    private lateinit var primary: TextView
    private lateinit var secondary: TextView
    private lateinit var deviceList: LinearLayout
    private lateinit var deviceHint: TextView
    private lateinit var refreshIcon: View
    private lateinit var usbTitle: TextView
    private lateinit var usbSub: TextView
    private val quick = ArrayList<LinearLayout>(2)
    private lateinit var permControl: LinearLayout
    private lateinit var permMedia: LinearLayout
    private lateinit var permIme: LinearLayout
    private lateinit var permControlState: TextView
    private lateinit var permMediaState: TextView
    private lateinit var permImeState: TextView
    private lateinit var floatSwitch: SwitchCompat

    private val handler = Handler(Looper.getMainLooper())
    private var scanning = false
    private var scanRun = 0

    private val beaconCache = ArrayList<PcBeacon>()

    override val view: View = act.scrollPage { col ->
        // ---------------------------------------------------------- 标题
        val head = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        head.addView(Ui.text(act, "MirrorDeck", 27f, Ui.TEXT, true))
        head.addView(LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }, LinearLayout.LayoutParams(0, 1, 1f))
        statusChip = Ui.tag(act, "未连接", Ui.TEXT3)
        head.addView(statusChip)
        col.addView(head)

        col.addView(Ui.caption(act, "电脑串流投屏工具 · 局域网直连", 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 6), 0, Ui.dp(act, 20))
        })

        // ---------------------------------------------------------- 连接卡
        val card = Ui.card(act, 18, 17)
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        dot = View(act).apply {
            background = Ui.ink(act, 0xFF4E5766.toInt(), 8f).apply { shape = android.graphics.drawable.GradientDrawable.OVAL }
        }
        row.addView(dot, LinearLayout.LayoutParams(Ui.dp(act, 8), Ui.dp(act, 8)).apply {
            rightMargin = Ui.dp(act, 9)
        })
        stateTitle = Ui.text(act, "连接到电脑", 16.5f, Ui.TEXT, true)
        row.addView(stateTitle)
        card.addView(row)

        stateSub = Ui.caption(act, "同一 Wi-Fi 下自动发现", 12.5f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 8), 0, 0)
        }
        card.addView(stateSub)

        metricsRow = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            visibility = View.GONE
        }
        metricsRow.addView(metricCell("分辨率") { resValue = it }, cellLp(left = 0))
        metricsRow.addView(metricCell("帧率") { fpsValue = it }, cellLp(left = 8))
        metricsRow.addView(metricCell("延迟") { latValue = it }, cellLp(left = 8))
        card.addView(metricsRow, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 14) })

        primary = Ui.primary(act, "扫描二维码", 50).apply {
            setOnClickListener { act.startScan() }
        }
        card.addView(primary, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 50)
        ).apply { topMargin = Ui.dp(act, 17) })

        // 只在「暂停中」出现：一键接上，其他时候不占版面
        secondary = Ui.ghost(act, "继续投屏", 44).apply {
            visibility = View.GONE
            setOnClickListener { CastService.instance?.setPaused(false) }
        }
        card.addView(secondary, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 44)
        ).apply { topMargin = Ui.dp(act, 9) })

        col.addView(card)

        // ---------------------------------------------------------- 快捷操作
        col.addView(sectionTitle("快捷操作"), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply {
            topMargin = Ui.dp(act, 22)
            bottomMargin = Ui.dp(act, 9)
        })

        val quickRow = LinearLayout(act).apply { orientation = LinearLayout.HORIZONTAL }
        quickRow.addView(quickButton("camera", "相机") { act.openPage("camera") }, quickLp(left = 0))
        // 同一个位置按状态切换：投屏中显示「断开连接」，断开后显示「重连」。
        quickRow.addView(quickButton("reconnect", "重新连接") { onDisconnectButton() }, quickLp(left = 9))
        col.addView(quickRow)

        // ---------------------------------------------------------- 附近电脑
        val nearCard = Ui.card(act, 18, 16)
        val nearHead = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        nearHead.addView(IconView(act, "wifi-arc", 17, Ui.TEXT2), LinearLayout.LayoutParams(
            Ui.dp(act, 17), Ui.dp(act, 17)
        ).apply { rightMargin = Ui.dp(act, 8) })
        nearHead.addView(Ui.text(act, "附近的电脑", 14.5f, Ui.TEXT, true))
        nearHead.addView(LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }, LinearLayout.LayoutParams(0, 1, 1f))
        nearHead.addView(Ui.text(act, "全部", 12f, Ui.ACCENT).apply {
            isClickable = true
            setOnClickListener { act.openPage("devices") }
            setPadding(0, 0, Ui.dp(act, 12), 0)
        })
        refreshIcon = IconView(act, "loop", 17, Ui.TEXT3).apply {
            isClickable = true
            setOnClickListener { scanNow(true) }
        }
        nearHead.addView(refreshIcon)
        nearCard.addView(nearHead)

        deviceList = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        nearCard.addView(deviceList, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 10) })

        deviceHint = Ui.caption(act, "正在找同 Wi-Fi 下的电脑…", 11.5f, Ui.TEXT3)
        nearCard.addView(deviceHint, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 6) })
        col.addView(nearCard, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 16) })

        // ---------------------------------------------------------- USB
        val usb = Ui.card(act, 18, 15).apply {
            isClickable = true
            setOnClickListener { showUsbGuide() }
        }
        val usbRow = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        usbRow.addView(IconView(act, "usb-trident", 20, Ui.TEXT2), LinearLayout.LayoutParams(
            Ui.dp(act, 20), Ui.dp(act, 20)
        ).apply { rightMargin = Ui.dp(act, 12) })
        val usbCol = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        usbTitle = Ui.text(act, "USB 有线连接", 14f, Ui.TEXT, true)
        usbSub = Ui.caption(act, "插上数据线，电脑端会自动认出这台手机", 11.5f, Ui.TEXT3)
            .apply { setPadding(0, Ui.dp(act, 3), 0, 0) }
        usbCol.addView(usbTitle)
        usbCol.addView(usbSub)
        usbRow.addView(usbCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        usbRow.addView(IconView(act, "chevron", 16, Ui.TEXT3))
        usb.addView(usbRow)
        col.addView(usb, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 10) })

        // ---------------------------------------------------------- 权限
        col.addView(sectionTitle("还需要打开的权限"), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply {
            topMargin = Ui.dp(act, 22)
            bottomMargin = Ui.dp(act, 9)
        })

        val permCard = Ui.card(act, 16, 4)
        permControl = permRow("反向控制", "用电脑鼠标点手机屏幕，需要无障碍服务") { st ->
            permControlState = st
        }.apply { setOnClickListener { openAccessibility() } }
        permCard.addView(permControl)
        permCard.addView(Ui.divider(act), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 1
        ).apply { leftMargin = Ui.dp(act, 38) })
        permIme = permRow("电脑输入法", "在手机上用电脑键盘打字，需要启用 MirrorDeck 输入法") { st ->
            permImeState = st
        }.apply { setOnClickListener { openInputMethod() } }
        permCard.addView(permIme)
        permCard.addView(Ui.divider(act), LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 1
        ).apply { leftMargin = Ui.dp(act, 38) })
        permMedia = permRow("通知使用权", "电脑端显示手机视频进度、拖动跳转") { st ->
            permMediaState = st
        }.apply { setOnClickListener { openNotificationAccess() } }
        permCard.addView(permMedia)
        col.addView(permCard)

        // ---------------------------------------------------------- 悬浮窗
        val floatCard = Ui.card(act, 16, 6)
        floatSwitch = SwitchCompat(act).apply {
            isChecked = PhonePrefs.of(act).floatWidget
            setOnCheckedChangeListener { _, on ->
                PhonePrefs.of(act).floatWidget = on
                if (on) {
                    if (!Settings.canDrawOverlays(act)) requestOverlay()
                    else if (CastState.active) FloatService.show(act)
                } else {
                    FloatService.hide(act)
                }
            }
        }
        floatCard.addView(Ui.row(
            act, "投屏悬浮控件", "横竖屏、截图、结束投屏，可收成小球隐藏", floatSwitch
        ))
        col.addView(floatCard, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 16) })

        col.addView(Ui.caption(
            act,
            "手机静音时电脑端依然有声音；投屏期间请保持应用在后台。",
            11.5f, 0xFF4E5766.toInt(),
        ).apply { setPadding(0, Ui.dp(act, 18), 0, 0) })
    }

    // ------------------------------------------------------------------ 小部件
    private fun cellLp(left: Int) = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        .apply { leftMargin = Ui.dp(act, left) }

    private fun metricCell(label: String, bind: (TextView) -> Unit): LinearLayout {
        val cell = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            background = Ui.ink(act, 0x66101319, 11f)
            setPadding(Ui.dp(act, 12), Ui.dp(act, 10), Ui.dp(act, 12), Ui.dp(act, 10))
        }
        val value = Ui.text(act, "—", 15.5f, Ui.TEXT, true)
        cell.addView(value)
        cell.addView(Ui.text(act, label, 10.5f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, 0)
        })
        bind(value)
        return cell
    }

    private fun sectionTitle(s: String): TextView = Ui.text(act, s, 12.5f, Ui.TEXT3, true)

    private fun quickLp(left: Int) = LinearLayout.LayoutParams(0, Ui.dp(act, 78), 1f)
        .apply { leftMargin = Ui.dp(act, left) }

    private fun quickButton(icon: String, label: String, action: () -> Unit): LinearLayout {
        val box = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            background = Ui.ink(act, 0x99171C24.toInt(), 14f, 1, Ui.BORDER)
            isClickable = true
            setOnClickListener { action() }
        }
        val iconView = IconView(act, icon, 22, Ui.TEXT2)
        box.addView(iconView)
        box.addView(Ui.text(act, label, 11.5f, Ui.TEXT2).apply {
            setPadding(0, Ui.dp(act, 6), 0, 0)
            gravity = Gravity.CENTER
        })
        quick.add(box)
        return box
    }

    private fun permRow(title: String, sub: String, bind: (TextView) -> Unit): LinearLayout {
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 13), 0, Ui.dp(act, 13))
            isClickable = true
        }
        val red = View(act).apply {
            background = Ui.ink(act, Ui.ERR, 4f).apply { shape = android.graphics.drawable.GradientDrawable.OVAL }
            tag = "red"
        }
        row.addView(red, LinearLayout.LayoutParams(Ui.dp(act, 6), Ui.dp(act, 6)).apply {
            rightMargin = Ui.dp(act, 10)
        })
        val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        col.addView(Ui.text(act, title, 14f, Ui.TEXT))
        col.addView(Ui.caption(act, sub, 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, 0)
        })
        row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val state = Ui.text(act, "未开启", 12f, Ui.ERR)
        row.addView(state)
        row.addView(IconView(act, "chevron", 14, Ui.TEXT3), LinearLayout.LayoutParams(
            Ui.dp(act, 14), Ui.dp(act, 14)
        ).apply { leftMargin = Ui.dp(act, 6) })
        bind(state)
        return row
    }

    // ------------------------------------------------------------------ 刷新
    override fun onShow() {
        scanNow(false)
    }

    override fun onTick() {
        val active = CastState.active
        val paused = CastState.paused
        val phase = CastState.phase
        val reconnecting = phase == CastState.Phase.RECONNECTING
        val softDisconnected = CastService.instance?.isSoftDisconnected() == true
        val online = (phase == CastState.Phase.ONLINE || active) && !softDisconnected
        when {
            reconnecting -> {
                statusChip.text = "重连中"
                statusChip.setTextColor(Ui.ACCENT)
                stateTitle.text = "正在重连 ${CastState.pcName.ifBlank { "电脑" }}"
                stateSub.text = CastState.detail.ifBlank { "使用已保留的配对信息，不用重新扫码" }
                dot.background?.let {
                    (it as? android.graphics.drawable.GradientDrawable)?.setColor(Ui.ACCENT)
                }
            }
            online && paused -> {
                statusChip.text = "已暂停"
                statusChip.setTextColor(Ui.ACCENT)
                stateTitle.text = CastState.pcName.ifBlank { "已连接" } + " · 已暂停"
                stateSub.text = "电脑端停在最后一帧，点下面「继续投屏」接上"
                dot.background?.let {
                    (it as? android.graphics.drawable.GradientDrawable)?.setColor(Ui.ACCENT)
                }
            }
            online -> {
                statusChip.text = "已连接"
                statusChip.setTextColor(Ui.OK)
                stateTitle.text = CastState.pcName.ifBlank { "已连接电脑" }
                stateSub.text = CastState.detail
                dot.background?.let {
                    (it as? android.graphics.drawable.GradientDrawable)?.setColor(Ui.OK)
                }
            }
            else -> {
                statusChip.text = "未连接"
                statusChip.setTextColor(Ui.TEXT3)
                stateTitle.text = "还没连接电脑"
                stateSub.text = "在电脑上打开「MirrorDeck」→「配对」；手机扫码，或从下面「附近的电脑」里点这台电脑"
                dot.background?.let {
                    (it as? android.graphics.drawable.GradientDrawable)?.setColor(0xFF4E5766.toInt())
                }
            }
        }
        if (!active) {
            // 断开、重连失败这类状态必须原样显示，不能再被“未连接”盖掉。
            val status = CastState.status
            statusChip.text = status
            if (status.isNotBlank() && status != "未连接") {
                statusChip.setTextColor(Ui.ACCENT)
                stateTitle.text = status
                stateSub.text = CastState.detail
            }
        }

        metricsRow.visibility = if (online && !reconnecting) View.VISIBLE else View.GONE
        if (online) {
            resValue.text = if (CastState.width > 0) "${CastState.width}×${CastState.height}" else "—"
            fpsValue.text = if (CastState.fps > 0) "${CastState.fps} fps" else "—"
            latValue.text = if (CastState.latencyMs in 0..998) "${CastState.latencyMs} ms" else "—"
        }

        primary.text = if (online) "重新扫码连接" else "扫描二维码"
        secondary.visibility = if (paused) View.VISIBLE else View.GONE

        // 同一个按钮：投屏中显示并执行「断开连接」，断开后显示并执行「重连」。
        val stateBox = quick.getOrNull(1)
        val stateLabel = when {
            reconnecting -> "重连中…"
            online -> "断开连接"
            CastState.standby -> "等待电脑投屏"
            else -> "重新连接"
        }
        (stateBox?.getChildAt(0) as? IconView)?.setIcon(if (online) "disconnect" else "reconnect")
        (stateBox?.getChildAt(1) as? TextView)?.text = stateLabel
        stateBox?.alpha = if (reconnecting) 0.55f else 1f

        // 权限红点：每次回到页面都会重新判断
        paintPermission(permControl, permControlState, isAccessibilityOn())
        paintPermission(permMedia, permMediaState, isNotificationAccessOn())
        paintImePermission()

        // 熄屏策略：投屏中且用户没允许熄屏，就保持常亮
        val p = PhonePrefs.of(act)
        if (CastState.active && !p.allowScreenOff) {
            act.window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            act.window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun paintPermission(row: LinearLayout, state: TextView, granted: Boolean) {
        val red = row.getChildAt(0)
        red.visibility = if (granted) View.GONE else View.VISIBLE
        state.text = if (granted) "已开启" else "未开启"
        state.setTextColor(if (granted) Ui.OK else Ui.ERR)
    }

    private fun isAccessibilityOn(): Boolean {
        // 以系统实际启用的服务列表为准，兼容不同 ROM 把 short/full 组件名写进 Secure 设置。
        val mgr = act.getSystemService(AccessibilityManager::class.java)
        if (mgr != null) {
            val on = mgr.getEnabledAccessibilityServiceList(
                AccessibilityServiceInfo.FEEDBACK_ALL_MASK
            ).any { info ->
                val si = info.resolveInfo?.serviceInfo ?: return@any false
                si.packageName == act.packageName &&
                    si.name.endsWith(".ControlAccessibilityService")
            }
            if (on) return true
        }

        val enabled = Settings.Secure.getString(
            act.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES
        ).orEmpty()
        return enabled.split(':').any { item ->
            val component = ComponentName.unflattenFromString(item) ?: return@any false
            component.packageName == act.packageName &&
                component.className.endsWith(".ControlAccessibilityService")
        }
    }

    private fun isNotificationAccessOn(): Boolean {
        val enabled = Settings.Secure.getString(
            act.contentResolver, "enabled_notification_listeners"
        ).orEmpty()
        return enabled.contains(act.packageName)
    }

    private fun isImeEnabled(): Boolean {
        val imm = act.getSystemService(Context.INPUT_METHOD_SERVICE)
            as android.view.inputmethod.InputMethodManager
        val service = MirrorImeService::class.java.name
        return imm.enabledInputMethodList.any {
            it.packageName == act.packageName && it.serviceName == service
        }
    }

    private fun isImeSelected(): Boolean {
        val raw = Settings.Secure.getString(
            act.contentResolver, Settings.Secure.DEFAULT_INPUT_METHOD
        ).orEmpty()
        val current = ComponentName.unflattenFromString(raw) ?: return false
        return current.packageName == act.packageName &&
            current.className == MirrorImeService::class.java.name
    }

    private fun paintImePermission() {
        val enabled = isImeEnabled()
        val selected = isImeSelected()
        permIme.getChildAt(0)?.let {
            it.visibility = if (selected) View.GONE else View.VISIBLE
        }
        permImeState.text = when {
            selected -> "已选中"
            enabled -> "未选中"
            else -> "未开启"
        }
        permImeState.setTextColor(
            when {
                selected -> Ui.OK
                enabled -> Ui.WARN
                else -> Ui.ERR
            }
        )
    }

    // ------------------------------------------------------------------ 动作
    /** 快捷区同一个按钮：连接中是断开，断开后是重连。 */
    private fun onDisconnectButton() {
        if (CastState.standby) {
            act.toast("已和电脑配对，请在电脑上点「投屏」")
            return
        }
        val svc = CastService.instance
        if (svc?.isSoftDisconnected() == true) {
            if (CastState.active) {
                act.toast("正在重连，请稍等…")
                return
            }
            doReconnect()
            return
        }
        if (CastState.active) doDisconnect() else doReconnect()
    }

    private fun doDisconnect() {
        val svc = CastService.instance
        if (svc == null || !CastState.active) {
            act.toast("当前没有连接电脑")
            return
        }
        if (svc.disconnectKeepPairing()) {
            act.toast("已断开连接，配对信息已保留")
        } else {
            act.toast("断开失败，请再点一次")
        }
        onTick()
    }

    private fun doReconnect() {
        val svc = CastService.instance
        if (svc?.isSoftDisconnected() == true && CastState.active) {
            act.toast("正在重连，请稍等…")
            return
        }
        if (svc != null && CastState.active) {
            act.toast("当前已经连接")
            return
        }
        if (svc != null && svc.canReconnect()) {
            act.toast("正在用已保留的配对信息重连…")
            if (!svc.reconnect()) act.toast("暂时无法重连，请再点一次")
            onTick()
            return
        }
        // 服务已经退了（例如系统回收）：用本机记下的最近一台电脑直接连，
        // 只需要系统录屏授权，不用再扫码。
        val last = PhonePrefs.of(act).devices().firstOrNull()
        if (last != null) {
            act.toast("用上次的配对信息连接 ${last.name}…")
            act.connectTo(last)
            return
        }
        act.toast("还没有配对记录，请先扫码连接一次")
    }

    private fun doPause() {
        val svc = CastService.instance
        if (svc == null || !CastState.active) {
            act.toast("还没有在投屏")
            return
        }
        svc.togglePaused()
        onTick()
    }

    private fun openAccessibility() {
        runCatching { act.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            .onFailure { act.toast("请到 设置 → 无障碍 中手动开启") }
        act.toast("在列表中找到「MirrorDeck」并开启")
    }

    private fun openInputMethod() {
        if (!isImeEnabled()) {
            runCatching { act.startActivity(Intent(Settings.ACTION_INPUT_METHOD_SETTINGS)) }
                .onFailure { act.toast("请到 设置 → 系统 → 语言和输入法 中开启") }
            act.toast("打开「MirrorDeck 输入法」开关")
            return
        }
        runCatching {
            val imm = act.getSystemService(Context.INPUT_METHOD_SERVICE)
                as android.view.inputmethod.InputMethodManager
            imm.showInputMethodPicker()
        }.onFailure { act.toast("请到输入法选择器里选「MirrorDeck 输入法」") }
        act.toast("选择「MirrorDeck 输入法」")
    }

    private fun openNotificationAccess() {
        runCatching {
            act.startActivity(Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS"))
        }.onFailure {
            runCatching { act.startActivity(Intent(Settings.ACTION_SETTINGS)) }
            act.toast("请到 设置 → 通知 → 通知使用权 中开启「MirrorDeck」")
        }
        act.toast("在列表中找到「MirrorDeck」并允许")
    }

    private fun requestOverlay() {
        runCatching {
            act.startActivity(
                Intent(
                    Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    android.net.Uri.parse("package:$act.packageName"),
                )
            )
        }.onFailure { act.toast("请到 设置 → 应用 → 显示在其他应用上层 中允许") }
        act.toast("允许「MirrorDeck」显示在其他应用上层")
    }

    // ------------------------------------------------------------------ 扫描
    private fun scanNow(manual: Boolean) {
        if (scanning) return
        scanning = true
        val run = ++scanRun
        deviceHint.text = "正在找同 Wi-Fi 下的电脑…"
        refreshIcon.animate().rotationBy(360f).setDuration(600).start()
        Thread({
            val result = LanDiscovery.find(act, "", if (manual) 2200L else 1600L)
            act.runOnUiThread {
                scanning = false
                if (run != scanRun) return@runOnUiThread
                beaconCache.clear()
                beaconCache.addAll(result.beacons)
                renderDevices()
                if (result.beacons.isEmpty()) {
                    deviceHint.text = "没搜到。电脑端要停在「配对」页，且手机与电脑连的是同一个 Wi-Fi。"
                } else {
                    deviceHint.text = "同一个 Wi-Fi 下自动发现，点一台即可连接"
                }
            }
        }, "lan-scan").start()
    }

    private fun renderDevices() {
        deviceList.removeAllViews()
        for (b in beaconCache) {
            val row = LinearLayout(act).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = Ui.ink(act, 0x66101319, 12f)
                setPadding(Ui.dp(act, 12), Ui.dp(act, 11), Ui.dp(act, 12), Ui.dp(act, 11))
                isClickable = true
                setOnClickListener { act.connectToBeacon(b) }
            }
            row.addView(IconView(act, "monitor", 19, Ui.TEXT2), LinearLayout.LayoutParams(
                Ui.dp(act, 19), Ui.dp(act, 19)
            ).apply { rightMargin = Ui.dp(act, 11) })
            val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            col.addView(Ui.text(act, b.name, 14f, Ui.TEXT, true))
            col.addView(Ui.text(act, b.host, 11f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 2), 0, 0)
            })
            row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            val (tagText, tagColor) = when {
                b.open -> "一键连接" to Ui.OK
                b.verified -> "已验证" to Ui.OK
                else -> "可连接" to Ui.TEXT2
            }
            row.addView(Ui.tag(act, tagText, tagColor))
            deviceList.addView(row, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = Ui.dp(act, 7) })
        }
    }

    // ------------------------------------------------------------------ USB 引导
    private fun showUsbGuide() {
        val plugged = isUsbPlugged()
        val body = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            addView(Ui.caption(act, if (plugged) "检测到 USB 已插上。" else "还没检测到数据线，先插上再操作。", 12.5f,
                if (plugged) Ui.OK else Ui.WARN))
            for ((i, s) in listOf(
                "手机用数据线连上电脑，解锁后选「传输文件」",
                "手机上弹出「允许 USB 调试」时点允许",
                "电脑端首页点「连接设备」，画面就会出来；投屏期间别拔线",
            ).withIndex()) {
                addView(Ui.caption(act, "${i + 1}. $s", 12.5f, Ui.TEXT2).apply {
                    setPadding(0, Ui.dp(act, 8), 0, 0)
                })
            }
        }
        act.sheet(
            title = "USB 有线连接",
            message = "画面直接走数据线，手机端只需允许一次 USB 调试。",
            content = body,
            confirmText = "知道了",
        ) { d ->
            d.dismiss()
        }
    }

    private fun isUsbPlugged(): Boolean {
        val intent = act.registerReceiver(null, android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val plugged = intent?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0
        return plugged == BatteryManager.BATTERY_PLUGGED_USB
    }
}

private fun Context.dp(v: Int): Int = Ui.dp(this, v)
