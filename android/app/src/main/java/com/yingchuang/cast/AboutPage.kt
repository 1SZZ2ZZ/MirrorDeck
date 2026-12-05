package com.yingchuang.cast

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout

/** 关于与帮助：版本、支持入口、检查更新。 */
class AboutPage(act: MainActivity) : TabPage(act) {

    override val view: View = act.scrollPage { col ->
        val head = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val back = IconView(act, "chevron", 20, Ui.TEXT2).apply {
            rotation = 180f
            isClickable = true
            setOnClickListener { act.openPage("settings") }
        }
        head.addView(back, LinearLayout.LayoutParams(Ui.dp(act, 28), Ui.dp(act, 28)))
        head.addView(Ui.text(act, "关于与帮助", 22f, Ui.TEXT, true), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ).apply { leftMargin = Ui.dp(act, 8) })
        col.addView(head)

        val hero = Ui.card(act, 18, 22).apply {
            gravity = Gravity.CENTER_HORIZONTAL
        }
        hero.addView(IconView(act, "monitor", 34, Ui.ACCENT), LinearLayout.LayoutParams(
            Ui.dp(act, 34), Ui.dp(act, 34)
        ).apply { gravity = Gravity.CENTER_HORIZONTAL })
        hero.addView(Ui.text(act, "MirrorDeck", 24f, Ui.TEXT, true).apply {
            gravity = Gravity.CENTER
            setPadding(0, Ui.dp(act, 12), 0, 0)
        })
        hero.addView(Ui.caption(act, "1.7.8", 12f, Ui.TEXT3).apply {
            gravity = Gravity.CENTER
            setPadding(0, Ui.dp(act, 5), 0, 0)
        })
        hero.addView(Ui.caption(act, "电脑串流投屏工具 · 局域网直连", 11.5f, Ui.TEXT3).apply {
            gravity = Gravity.CENTER
            setPadding(0, Ui.dp(act, 8), 0, 0)
        })
        col.addView(hero, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 18) })

        col.addView(groupTitle("支持"))
        val support = Ui.card(act, 16, 4)
        support.addView(linkRow("help", "使用帮助", "第一次用，看完整连接流程") { act.openPage("help") })
        support.addView(Ui.divider(act))
        support.addView(linkRow("info", "常见问题", "连不上、画面卡、权限怎么开") { act.openPage("help") })
        support.addView(Ui.divider(act))
        support.addView(linkRow("monitor", "隐私政策", "数据只在局域网内传输") {
            act.toast("MirrorDeck 不上传画面，投屏数据只在同一局域网内传输")
        })
        support.addView(Ui.divider(act))
        support.addView(linkRow("files", "开源许可", "第三方组件与许可说明") {
            act.toast("开源许可：详见项目仓库中的 NOTICE 与依赖许可")
        })
        col.addView(support)

        col.addView(groupTitle("反馈"))
        val feedback = Ui.card(act, 16, 4)
        val feedbackRow = Ui.row(
            act, "遇到问题？", "复制诊断信息，附在反馈里更容易定位",
            Ui.text(act, "复制", 12f, Ui.ACCENT).apply {
                isClickable = true
                setOnClickListener {
                    val info = "MirrorDeck 1.7.8\nAndroid ${Build.VERSION.RELEASE}\n" +
                        "设备：${Build.MANUFACTURER} ${Build.MODEL}\n" +
                        "局域网投屏诊断信息"
                    val cm = act.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    cm.setPrimaryClip(ClipData.newPlainText("MirrorDeck诊断信息", info))
                    act.toast("诊断信息已复制")
                }
                setPadding(Ui.dp(act, 8), Ui.dp(act, 6), 0, Ui.dp(act, 6))
            },
        )
        feedback.addView(feedbackRow)
        col.addView(feedback)

        col.addView(Ui.ghost(act, "检查更新", 46).apply {
            setOnClickListener { act.toast("当前版本 1.7.8，已是最新版本") }
        }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 46)).apply {
            topMargin = Ui.dp(act, 22)
        })

        col.addView(Ui.caption(act, "Made for local casting", 10.5f, Ui.TEXT3).apply {
            gravity = Gravity.CENTER
            setPadding(0, Ui.dp(act, 18), 0, 0)
        })
    }

    private fun groupTitle(s: String): LinearLayout = LinearLayout(act).apply {
        orientation = LinearLayout.VERTICAL
        addView(Ui.text(act, s, 12.5f, Ui.TEXT3, true))
        setPadding(0, Ui.dp(act, 20), 0, Ui.dp(act, 8))
    }

    private fun linkRow(icon: String, title: String, sub: String, onClick: () -> Unit): LinearLayout {
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, Ui.dp(act, 12), 0, Ui.dp(act, 12))
            isClickable = true
            setOnClickListener { onClick() }
        }
        row.addView(IconView(act, icon, 18, Ui.TEXT2), LinearLayout.LayoutParams(
            Ui.dp(act, 18), Ui.dp(act, 18)
        ).apply { rightMargin = Ui.dp(act, 12) })
        val c = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        c.addView(Ui.text(act, title, 14f, Ui.TEXT))
        c.addView(Ui.caption(act, sub, 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, 0)
        })
        row.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(IconView(act, "chevron", 14, Ui.TEXT3))
        return row
    }

    override fun onTick() {}
}
