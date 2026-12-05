package com.yingchuang.cast

import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView

/** 设备：已配对电脑 + 同一 Wi-Fi 下发现的新电脑。 */
class DevicesPage(act: MainActivity) : TabPage(act) {

    private lateinit var pairedBox: LinearLayout
    private lateinit var nearbyBox: LinearLayout
    private lateinit var nearbyTag: TextView
    private lateinit var hint: TextView
    private var scanning = false
    private var near = ArrayList<PcBeacon>()

    override val view: View = act.scrollPage { col ->
        val head = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        head.addView(Ui.text(act, "设备", 22f, Ui.TEXT, true))
        head.addView(LinearLayout(act).apply { orientation = LinearLayout.VERTICAL },
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val refresh = IconView(act, "loop", 19, Ui.TEXT2).apply {
            isClickable = true
            setOnClickListener { scan() }
        }
        head.addView(refresh)
        col.addView(head)

        col.addView(Ui.caption(act, "同一 Wi-Fi 下自动发现", 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 5), 0, Ui.dp(act, 16))
        })

        col.addView(Ui.text(act, "已配对的电脑", 13f, Ui.TEXT2, true).apply {
            setPadding(0, 0, 0, Ui.dp(act, 8))
        })
        col.addView(Ui.card(act, 16, 12).apply {
            pairedBox = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            addView(pairedBox)
        })

        val nearHead = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 22), 0, Ui.dp(act, 8))
        }
        nearHead.addView(Ui.text(act, "附近的电脑", 13f, Ui.TEXT2, true))
        nearHead.addView(LinearLayout(act).apply { orientation = LinearLayout.VERTICAL },
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        nearbyTag = Ui.tag(act, "扫描中", Ui.TEXT3)
        nearHead.addView(nearbyTag)
        col.addView(nearHead)

        col.addView(Ui.card(act, 16, 12).apply {
            nearbyBox = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            addView(nearbyBox)
            hint = Ui.caption(act, "正在找同 Wi-Fi 下的电脑…", 11.5f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 8), 0, 0)
            }
            addView(hint)
        })

        col.addView(Ui.ghost(act, "扫码添加设备", 44).apply {
            setOnClickListener { act.startScan() }
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 44)).apply {
            topMargin = Ui.dp(act, 18)
        })
    }

    override fun onShow() {
        renderPaired()
        scan()
    }

    private fun renderPaired() {
        pairedBox.removeAllViews()
        val devices = PhonePrefs.of(act).devices()
        if (devices.isEmpty()) {
            pairedBox.addView(Ui.caption(
                act, "还没有配对过的电脑。扫码或从附近设备连上后，这里会出现它。",
                11.5f, Ui.TEXT3,
            ).apply { setPadding(0, Ui.dp(act, 4), 0, Ui.dp(act, 4)) })
            return
        }
        for ((i, d) in devices.withIndex()) {
            pairedBox.addView(deviceRow(d.name, "上次连接 · ${d.host}", "连接") {
                act.connectTo(d)
            })
            if (i != devices.lastIndex) pairedBox.addView(Ui.divider(act), LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 1
            ).apply { leftMargin = Ui.dp(act, 34) })
        }
    }

    private fun scan() {
        if (scanning) return
        scanning = true
        hint.text = "正在找同 Wi-Fi 下的电脑…"
        nearbyTag.text = "扫描中"
        Thread({
            val result = runCatching { LanDiscovery.find(act, "", 1600L) }.getOrNull()
            act.runOnUiThread {
                scanning = false
                near = ArrayList(result?.beacons.orEmpty())
                renderNearby()
            }
        }, "devices-scan").start()
    }

    private fun renderNearby() {
        nearbyBox.removeAllViews()
        val pairedHosts = PhonePrefs.of(act).devices().map { it.host }.toHashSet()
        val list = near.filterNot { pairedHosts.contains(it.host) }
        nearbyTag.text = if (list.isEmpty()) "0 台" else "${list.size} 台"
        if (list.isEmpty()) {
            hint.text = "没有发现新电脑。确认电脑端开着「无线配对」，手机和电脑在同一 Wi-Fi。"
            return
        }
        hint.text = ""
        for ((i, b) in list.withIndex()) {
            nearbyBox.addView(deviceRow(b.name, "在线 · ${b.host}", "连接") {
                act.connectToBeacon(b)
            })
            if (i != list.lastIndex) nearbyBox.addView(Ui.divider(act), LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 1
            ).apply { leftMargin = Ui.dp(act, 34) })
        }
    }

    private fun deviceRow(name: String, sub: String, action: String, onClick: () -> Unit): LinearLayout {
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 13), 0, Ui.dp(act, 13))
            isClickable = true
            setOnClickListener { onClick() }
        }
        row.addView(IconView(act, "monitor", 20, Ui.TEXT2), LinearLayout.LayoutParams(
            Ui.dp(act, 20), Ui.dp(act, 20)
        ).apply { rightMargin = Ui.dp(act, 12) })
        val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        col.addView(Ui.text(act, name, 14f, Ui.TEXT))
        col.addView(Ui.caption(act, sub, 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, 0)
        })
        row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(Ui.text(act, action, 12f, Ui.ACCENT_INK, true).apply {
            gravity = Gravity.CENTER
            background = Ui.ink(act, Ui.ACCENT, 12f)
            setPadding(Ui.dp(act, 14), Ui.dp(act, 7), Ui.dp(act, 14), Ui.dp(act, 7))
        })
        return row
    }

    override fun onTick() {}
}
