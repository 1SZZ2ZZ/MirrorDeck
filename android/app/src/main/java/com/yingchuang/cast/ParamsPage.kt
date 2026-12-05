package com.yingchuang.cast

import android.content.res.ColorStateList
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView

/** 投屏参数：分辨率、帧率、码率、编码器。 */
class ParamsPage(act: MainActivity) : TabPage(act) {

    private val prefs = PhonePrefs.of(act)

    override val view: View = act.scrollPage { col ->
        topBar(col, "投屏参数", "修改后下一次投屏生效")

        col.addView(groupTitle("画面"))
        val q = Ui.card(act, 16, 8)
        q.addView(Ui.row(act, "分辨率", "按手机屏幕长边换算，原生最清晰", Ui.Segmented(
            act, listOf("原生", "4K", "1080p", "720p"),
            when (prefs.resolution) {
                "4k" -> 1
                "1080p" -> 2
                "720p" -> 3
                else -> 0
            },
        ) { i ->
            prefs.resolution = when (i) {
                1 -> "4k"
                2 -> "1080p"
                3 -> "720p"
                else -> "native"
            }
            applyQuality()
        }, padV = 10))
        q.addView(Ui.divider(act))
        q.addView(Ui.row(act, "帧率", "追剧 30 帧够用，游戏/滑动选 60", Ui.Segmented(
            act, listOf("30", "60"), if (prefs.fps >= 60) 1 else 0,
        ) { i ->
            prefs.fps = if (i == 1) 60 else 30
            applyQuality()
        }, padV = 10))
        col.addView(q)

        col.addView(groupTitle("编码"))
        val enc = Ui.card(act, 16, 8)
        val bitrateValue = Ui.text(act, "${prefs.bitrateMbps} Mbps", 13f, Ui.ACCENT, true)
        val bitrateRow = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 6))
        }
        val btHead = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        btHead.addView(Ui.text(act, "码率", 14.5f, Ui.TEXT), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ))
        btHead.addView(bitrateValue)
        bitrateRow.addView(btHead)
        bitrateRow.addView(Ui.caption(act, "越高越清晰，也越吃 Wi-Fi；8～20 是稳的区间", 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, Ui.dp(act, 8))
        })
        val bar = seek(prefs.bitrateMbps.coerceIn(2, 50), 2, 50) { v ->
            prefs.bitrateMbps = v
            bitrateValue.text = "$v Mbps"
        }
        bar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                if (fromUser) bitrateValue.text = "${progress + 2} Mbps"
            }
            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {
                prefs.bitrateMbps = (sb?.progress ?: 0) + 2
                applyQuality()
            }
        })
        bitrateRow.addView(bar, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))
        enc.addView(bitrateRow)
        enc.addView(Ui.divider(act))
        enc.addView(Ui.row(act, "编码器", "H.265 同画质省一半带宽，老机器用 H.264", Ui.Segmented(
            act, listOf("H.264", "H.265"), if (prefs.codec == "h265") 1 else 0,
        ) { i ->
            prefs.codec = if (i == 1) "h265" else "h264"
            applyQuality()
        }, padV = 10))
        col.addView(enc)

        col.addView(Ui.primary(act, "保存参数", 48).apply {
            setOnClickListener { applyQuality() }
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 48)).apply {
            topMargin = Ui.dp(act, 22)
        })
    }

    private fun applyQuality() {
        CastService.instance?.applyLocalPrefs()
        if (CastState.active) act.toast("画质已应用，画面会闪一下") else act.toast("已保存，下次投屏生效")
    }

    private fun topBar(col: LinearLayout, title: String, sub: String) {
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val back = IconView(act, "chevron", 20, Ui.TEXT2).apply {
            rotation = 180f
            isClickable = true
            setOnClickListener { act.openPage("settings") }
        }
        row.addView(back, LinearLayout.LayoutParams(Ui.dp(act, 28), Ui.dp(act, 28)))
        row.addView(Ui.text(act, title, 22f, Ui.TEXT, true), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ).apply { leftMargin = Ui.dp(act, 8) })
        col.addView(row)
        col.addView(Ui.caption(act, sub, 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 5), 0, Ui.dp(act, 2))
        })
    }

    private fun groupTitle(s: String): TextView = Ui.text(act, s, 12.5f, Ui.TEXT3, true).apply {
        setPadding(0, Ui.dp(act, 20), 0, Ui.dp(act, 8))
    }

    private fun seek(progress: Int, min: Int, max: Int, onChange: (Int) -> Unit): SeekBar =
        SeekBar(act).apply {
            this.max = max - min
            this.progress = (progress - min).coerceIn(0, max - min)
            progressTintList = ColorStateList.valueOf(Ui.ACCENT)
            thumbTintList = ColorStateList.valueOf(Ui.ACCENT)
            progressBackgroundTintList = ColorStateList.valueOf(0xFF23313A.toInt())
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, p: Int, fromUser: Boolean) {
                    if (fromUser) onChange((sb?.progress ?: 0) + min)
                }
                override fun onStartTrackingTouch(sb: SeekBar?) {}
                override fun onStopTrackingTouch(sb: SeekBar?) {}
            })
        }

    override fun onTick() {}
}
