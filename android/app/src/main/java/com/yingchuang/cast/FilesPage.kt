package com.yingchuang.cast

import android.Manifest
import android.app.Dialog
import android.content.ContentUris
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Log
import android.util.LruCache
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.FrameLayout
import android.widget.GridView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.content.ContextCompat
import java.util.concurrent.Executors

/** 文件页：相册多选发送、本地文件上传、电脑发来的接收目录。 */
class FilesPage(act: MainActivity) : TabPage(act) {

    data class MediaItem(val uri: Uri, val name: String, val size: Long, val isVideo: Boolean, val added: Long)

    private val selected = LinkedHashSet<Uri>()
    private val photos = ArrayList<MediaItem>()
    private val staged = ArrayList<FileSender.Item>()

    private lateinit var albumView: View
    private lateinit var fileView: View
    private lateinit var inboxView: View
    private lateinit var grid: GridView
    private lateinit var albumEmpty: TextView
    private lateinit var sendBar: LinearLayout
    private lateinit var sendLabel: TextView
    private lateinit var stagedList: LinearLayout
    private lateinit var inboxList: LinearLayout
    private lateinit var inboxHint: TextView

    private var tab = 0
    private val segmented by lazy { Ui.Segmented(act, listOf("最近", "本机", "接收"), 0) { i ->
        tab = i
        paintTab()
    } }

    private val thumbs = LruCache<String, android.graphics.Bitmap>(80)
    private val loader = Executors.newFixedThreadPool(3) { r ->
        Thread(r, "thumb").apply { isDaemon = true }
    }
    private val ui = Handler(Looper.getMainLooper())

    override val view: View = LinearLayout(act).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(Ui.dp(act, 18), Ui.dp(act, 26), Ui.dp(act, 18), 0)

        addView(Ui.text(act, "文件", 22f, Ui.TEXT, true))
        addView(Ui.caption(act, "照片、视频和文件直接推给电脑，局域网直传", 12f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 5), 0, Ui.dp(act, 16))
        })

        segmented.layoutParams = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        )
        addView(segmented)

        val body = FrameLayout(act)
        albumView = buildAlbum()
        fileView = buildFiles()
        inboxView = buildInbox()
        for (v in listOf(albumView, fileView, inboxView)) {
            body.addView(v, FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
            ).apply { topMargin = Ui.dp(act, 14) })
        }
        addView(body, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))
    }

    // ------------------------------------------------------------------ 相册
    private fun buildAlbum(): View {
        val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        val head = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, Ui.dp(act, 8))
        }
        head.addView(Ui.text(act, "最近的图片和视频", 13f, Ui.TEXT2), LinearLayout.LayoutParams(
            0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ))
        val all = Ui.text(act, "全选", 12.5f, Ui.ACCENT).apply {
            isClickable = true
            setOnClickListener { toggleSelectAll() }
        }
        head.addView(all)
        col.addView(head)
        col.addView(Ui.caption(act, "点开预览 · 长按多选", 10.5f, Ui.TEXT3).apply {
            setPadding(0, 0, 0, Ui.dp(act, 8))
        })

        grid = GridView(act).apply {
            numColumns = 3
            horizontalSpacing = Ui.dp(act, 5)
            verticalSpacing = Ui.dp(act, 5)
            stretchMode = GridView.STRETCH_COLUMN_WIDTH
            adapter = AlbumAdapter()
            setOnItemClickListener { _, _, pos, _ -> openPreview(pos) }
            setOnItemLongClickListener { _, _, pos, _ ->
                val item = photos.getOrNull(pos) ?: return@setOnItemLongClickListener false
                if (selected.contains(item.uri)) selected.remove(item.uri) else selected.add(item.uri)
                (grid.adapter as AlbumAdapter).notifyDataSetChanged()
                paintSendBar()
                true
            }
        }
        col.addView(grid, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ))

        albumEmpty = Ui.caption(act, "正在读取相册…", 12.5f, Ui.TEXT3).apply {
            gravity = Gravity.CENTER
            setPadding(0, Ui.dp(act, 40), 0, 0)
        }
        col.addView(albumEmpty)

        sendBar = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Ui.ink(act, 0xF21B212A.toInt(), 14f, 1, Ui.BORDER)
            setPadding(Ui.dp(act, 14), Ui.dp(act, 10), Ui.dp(act, 12), Ui.dp(act, 10))
            visibility = View.GONE
        }
        sendLabel = Ui.text(act, "", 13f, Ui.TEXT)
        sendBar.addView(sendLabel, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val send = Ui.text(act, "发送", 13f, Ui.ACCENT_INK, true).apply {
            background = Ui.ink(act, Ui.ACCENT, 10f)
            setPadding(Ui.dp(act, 18), Ui.dp(act, 8), Ui.dp(act, 18), Ui.dp(act, 8))
            isClickable = true
            setOnClickListener { sendMedia() }
        }
        sendBar.addView(send)
        col.addView(sendBar, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply {
            topMargin = Ui.dp(act, 8)
            bottomMargin = Ui.dp(act, 10)
        })
        return col
    }

    private fun openPreview(index: Int) {
        val item = photos.getOrNull(index) ?: return
        if (item.isVideo) {
            act.toast("视频先发送到电脑播放；图片可以直接在这里预览")
            return
        }
        val dlg = Dialog(act, android.R.style.Theme_Black_NoTitleBar_Fullscreen)
        val root = FrameLayout(act).apply { setBackgroundColor(Color.BLACK) }
        val image = ImageView(act).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            contentDescription = item.name
            runCatching { setImageURI(item.uri) }
            setOnClickListener { dlg.dismiss() }
        }
        root.addView(image, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ))

        val top = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = Ui.ink(act, 0x8C000000.toInt(), 0f)
            setPadding(Ui.dp(act, 18), Ui.dp(act, 28), Ui.dp(act, 18), Ui.dp(act, 10))
        }
        val back = IconView(act, "chevron", 20, Color.WHITE).apply {
            rotation = 180f
            isClickable = true
            setOnClickListener { dlg.dismiss() }
        }
        top.addView(back, LinearLayout.LayoutParams(Ui.dp(act, 30), Ui.dp(act, 30)))
        top.addView(LinearLayout(act).apply { orientation = LinearLayout.VERTICAL },
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        top.addView(Ui.text(act, "${index + 1} / ${photos.size}", 13f, Color.WHITE, true))
        root.addView(top, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { gravity = Gravity.TOP })

        val bottom = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            background = Ui.ink(act, 0xE6000000.toInt(), 0f)
            setPadding(Ui.dp(act, 20), Ui.dp(act, 14), Ui.dp(act, 20), Ui.dp(act, 24))
        }
        bottom.addView(Ui.text(act, item.name, 13f, Color.WHITE))
        bottom.addView(Ui.caption(act, "${human(item.size)} · ${if (item.isVideo) "视频" else "图片"}", 11f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 4), 0, Ui.dp(act, 12))
        })
        val actions = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val choose = Ui.text(
            act, if (selected.contains(item.uri)) "已选择" else "选择", 13f, Ui.TEXT2,
        ).apply {
            gravity = Gravity.CENTER
            background = Ui.ink(act, 0xCC1A232B.toInt(), 12f, 1, Ui.BORDER)
            setPadding(0, Ui.dp(act, 11), 0, Ui.dp(act, 11))
            isClickable = true
        }
        choose.setOnClickListener {
            if (selected.contains(item.uri)) selected.remove(item.uri) else selected.add(item.uri)
            choose.text = if (selected.contains(item.uri)) "已选择" else "选择"
            (grid.adapter as AlbumAdapter).notifyDataSetChanged()
            paintSendBar()
        }
        actions.addView(choose, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val send = Ui.text(act, "发送到电脑", 13f, Ui.ACCENT_INK, true).apply {
            gravity = Gravity.CENTER
            background = Ui.ink(act, Ui.ACCENT, 12f)
            setPadding(0, Ui.dp(act, 11), 0, Ui.dp(act, 11))
            isClickable = true
            setOnClickListener {
                sendUris(listOf(item.uri))
                dlg.dismiss()
            }
        }
        actions.addView(send, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
            leftMargin = Ui.dp(act, 10)
        })
        bottom.addView(actions)
        root.addView(bottom, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { gravity = Gravity.BOTTOM })

        dlg.setContentView(root)
        dlg.show()
        dlg.window?.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
    }

    private fun toggleSelectAll() {
        if (selected.size == photos.size) {
            selected.clear()
        } else {
            photos.forEach { selected.add(it.uri) }
        }
        (grid.adapter as AlbumAdapter).notifyDataSetChanged()
        paintSendBar()
    }

    private fun paintSendBar() {
        if (selected.isEmpty()) {
            sendBar.visibility = View.GONE
            return
        }
        sendBar.visibility = View.VISIBLE
        var bytes = 0L
        photos.filter { selected.contains(it.uri) }.forEach { bytes += it.size }
        sendLabel.text = "已选 ${selected.size} 项 · " + human(bytes)
    }

    private fun sendMedia() {
        sendUris(selected.toList())
    }

    private fun sendUris(uris: List<Uri>) {
        if (uris.isEmpty()) return
        val svc = CastService.instance
        if (svc == null || !CastState.active) {
            act.toast("先连上电脑再发送")
            return
        }
        act.toast("开始发送 ${uris.size} 项…")
        svc.sendFiles(uris) { done, err ->
            act.runOnUiThread {
                act.toast(if (done > 0) "已发送 $done 个文件到电脑" else err.ifBlank { "发送失败" })
                if (done > 0) {
                    selected.clear()
                    (grid.adapter as AlbumAdapter).notifyDataSetChanged()
                    paintSendBar()
                }
            }
        }
    }

    private fun loadAlbum() {
        val ctx = act
        loader.execute {
            val out = ArrayList<MediaItem>()
            val projection = arrayOf(
                MediaStore.MediaColumns._ID,
                MediaStore.MediaColumns.DISPLAY_NAME,
                MediaStore.MediaColumns.SIZE,
                MediaStore.MediaColumns.DATE_ADDED,
            )
            val collections = listOf(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI to false,
                MediaStore.Video.Media.EXTERNAL_CONTENT_URI to true,
            )
            for ((collection, isVideo) in collections) {
                runCatching {
                    ctx.contentResolver.query(
                        collection, projection, null, null,
                        "${MediaStore.MediaColumns.DATE_ADDED} DESC",
                    )?.use { c ->
                        while (c.moveToNext() && out.size < 240) {
                            val id = c.getLong(0)
                            val name = c.getString(1) ?: "文件"
                            val size = c.getLong(2)
                            val added = c.getLong(3)
                            val uri = ContentUris.withAppendedId(collection, id)
                            out.add(MediaItem(uri, name, size, isVideo, added))
                        }
                    }
                }.onFailure { Log.w("FilesPage", "query failed", it) }
            }
            out.sortByDescending { it.added }
            ui.post {
                photos.clear()
                photos.addAll(out)
                (grid.adapter as AlbumAdapter).notifyDataSetChanged()
                albumEmpty.visibility = if (out.isEmpty()) View.VISIBLE else View.GONE
                albumEmpty.text = if (out.isEmpty()) "相册里没有读到图片，检查一下存储权限" else ""
            }
        }
    }

    private inner class AlbumAdapter : BaseAdapter() {
        override fun getCount(): Int = photos.size
        override fun getItem(position: Int): Any = photos[position]
        override fun getItemId(position: Int): Long = position.toLong()

        override fun getView(position: Int, convert: View?, parent: ViewGroup?): View {
            val cell = convert as? FrameLayout ?: FrameLayout(act).apply {
                layoutParams = android.widget.AbsListView.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 108)
                )
                val img = ImageView(act).apply {
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    setBackgroundColor(0x33FFFFFF)
                }
                addView(img, FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
                ))
                val veil = View(act).apply { setBackgroundColor(0x66101319) }
                addView(veil, FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
                ))
                val mark = TextView(act).apply {
                    text = "✓"
                    setTextColor(Ui.ACCENT_INK)
                    textSize = 11f
                    gravity = Gravity.CENTER
                    background = Ui.ink(act, Ui.ACCENT, 9f).apply { shape = android.graphics.drawable.GradientDrawable.OVAL }
                }
                addView(mark, FrameLayout.LayoutParams(Ui.dp(act, 18), Ui.dp(act, 18)).apply {
                    gravity = Gravity.TOP or Gravity.END
                    topMargin = Ui.dp(act, 5)
                    rightMargin = Ui.dp(act, 5)
                })
                addView(TextView(act).apply {
                    text = "▶"
                    setTextColor(0xEEFFFFFF.toInt())
                    textSize = 10f
                    tag = "play"
                }, FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { gravity = Gravity.BOTTOM or Gravity.START; leftMargin = Ui.dp(act, 5); bottomMargin = Ui.dp(act, 4) })
            }
            val item = photos[position]
            val img = cell.getChildAt(0) as ImageView
            val veil = cell.getChildAt(1)
            val mark = cell.getChildAt(2) as TextView
            val play = cell.getChildAt(3)
            play.visibility = if (item.isVideo) View.VISIBLE else View.GONE
            val on = selected.contains(item.uri)
            veil.visibility = if (on) View.VISIBLE else View.GONE
            mark.visibility = if (on) View.VISIBLE else View.GONE
            val key = item.uri.toString()
            img.tag = key
            val cached = thumbs.get(key)
            if (cached != null) {
                img.setImageBitmap(cached)
            } else {
                img.setImageDrawable(null)
                loader.execute {
                    val bmp = runCatching {
                        act.contentResolver.loadThumbnail(item.uri, android.util.Size(320, 320), null)
                    }.getOrNull()
                    if (bmp != null) {
                        thumbs.put(key, bmp)
                        ui.post { if (img.tag == key) img.setImageBitmap(bmp) }
                    }
                }
            }
            return cell
        }
    }

    // ------------------------------------------------------------------ 本机文件
    private fun buildFiles(): View {
        val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        val pickCard = Ui.card(act, 18, 18).apply {
            isClickable = true
            setOnClickListener {
                act.pickFiles { uris ->
                    staged.clear()
                    val sender = FileSender(act)
                    uris.forEach { staged.add(sender.resolve(it)) }
                    renderStaged()
                    if (uris.isNotEmpty()) act.toast("已选 ${uris.size} 个文件")
                }
            }
        }
        val row = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row.addView(IconView(act, "upload", 22, Ui.ACCENT), LinearLayout.LayoutParams(
            Ui.dp(act, 22), Ui.dp(act, 22)
        ).apply { rightMargin = Ui.dp(act, 12) })
        val texts = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        texts.addView(Ui.text(act, "选择手机里的文件", 14.5f, Ui.TEXT, true))
        texts.addView(Ui.caption(act, "文档、压缩包、安装包都能发，支持多选", 11.5f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 3), 0, 0)
        })
        row.addView(texts, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(IconView(act, "chevron", 16, Ui.TEXT3))
        pickCard.addView(row)
        col.addView(pickCard)

        stagedList = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        col.addView(stagedList, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 12) })

        col.addView(Ui.caption(act, "传文件时画面会稍微卡一点，传完自动恢复。", 11.5f, Ui.TEXT3).apply {
            setPadding(0, Ui.dp(act, 14), 0, 0)
        })
        val sv = ScrollView(act).apply { addView(col) }
        return sv
    }

    private fun renderStaged() {
        stagedList.removeAllViews()
        if (staged.isEmpty()) return
        for (item in staged) {
            val row = LinearLayout(act).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = Ui.ink(act, 0x66101319, 12f)
                setPadding(Ui.dp(act, 12), Ui.dp(act, 11), Ui.dp(act, 12), Ui.dp(act, 11))
            }
            row.addView(IconView(act, "files", 18, Ui.TEXT2), LinearLayout.LayoutParams(
                Ui.dp(act, 18), Ui.dp(act, 18)
            ).apply { rightMargin = Ui.dp(act, 10) })
            val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
            col.addView(Ui.text(act, item.name, 13.5f, Ui.TEXT))
            col.addView(Ui.text(act, human(item.size), 11f, Ui.TEXT3).apply {
                setPadding(0, Ui.dp(act, 2), 0, 0)
            })
            row.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            stagedList.addView(row, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = Ui.dp(act, 6) })
        }
        val go = Ui.primary(act, "发送到电脑", 46).apply {
            setOnClickListener {
                val svc = CastService.instance
                if (svc == null || !CastState.active) {
                    act.toast("先连上电脑再发送")
                    return@setOnClickListener
                }
                val uris = staged.map { it.uri }
                svc.sendFiles(uris) { done, err ->
                    act.runOnUiThread {
                        act.toast(if (done > 0) "已发送 $done 个文件" else err.ifBlank { "发送失败" })
                        if (done > 0) {
                            staged.clear()
                            renderStaged()
                        }
                    }
                }
            }
        }
        stagedList.addView(go, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(act, 46)
        ).apply { topMargin = Ui.dp(act, 8) })
    }

    // ------------------------------------------------------------------ 接收目录
    private fun buildInbox(): View {
        val col = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        inboxHint = Ui.caption(act, "电脑发来的文件会存到「下载 / MirrorDeck」", 11.5f, Ui.TEXT3)
        col.addView(inboxHint)
        inboxList = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
        col.addView(inboxList, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ).apply { topMargin = Ui.dp(act, 12) })
        return ScrollView(act).apply { addView(col) }
    }

    private fun loadInbox() {
        val ctx = act
        loader.execute {
            val rows = ArrayList<Triple<String, Long, Uri>>()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                runCatching {
                    val collection = MediaStore.Downloads.EXTERNAL_CONTENT_URI
                    ctx.contentResolver.query(
                        collection,
                        arrayOf(
                            MediaStore.Downloads._ID,
                            MediaStore.Downloads.DISPLAY_NAME,
                            MediaStore.Downloads.SIZE,
                            MediaStore.Downloads.RELATIVE_PATH,
                        ),
                        "${MediaStore.Downloads.RELATIVE_PATH} LIKE ?",
                        arrayOf("%MirrorDeck%"),
                        "${MediaStore.Downloads.DATE_ADDED} DESC",
                    )?.use { c ->
                        while (c.moveToNext()) {
                            val id = c.getLong(0)
                            rows.add(
                                Triple(
                                    c.getString(1) ?: "文件",
                                    c.getLong(2),
                                    ContentUris.withAppendedId(collection, id),
                                )
                            )
                        }
                    }
                }.onFailure { Log.w("FilesPage", "inbox query failed", it) }
            }
            ui.post {
                inboxList.removeAllViews()
                if (rows.isEmpty()) {
                    inboxHint.text = "还没有收到文件。电脑端「无线配对」页可以给手机发文件。"
                    return@post
                }
                inboxHint.text = "共 ${rows.size} 个文件 · 存在「下载 / MirrorDeck」"
                for ((name, size, uri) in rows.take(60)) {
                    val row = LinearLayout(act).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        background = Ui.ink(act, 0x66101319, 12f)
                        setPadding(Ui.dp(act, 12), Ui.dp(act, 11), Ui.dp(act, 12), Ui.dp(act, 11))
                        isClickable = true
                        setOnClickListener { openFile(uri) }
                    }
                    row.addView(IconView(act, "image", 18, Ui.TEXT2), LinearLayout.LayoutParams(
                        Ui.dp(act, 18), Ui.dp(act, 18)
                    ).apply { rightMargin = Ui.dp(act, 10) })
                    val c2 = LinearLayout(act).apply { orientation = LinearLayout.VERTICAL }
                    c2.addView(Ui.text(act, name, 13f, Ui.TEXT))
                    c2.addView(Ui.text(act, human(size), 11f, Ui.TEXT3).apply {
                        setPadding(0, Ui.dp(act, 2), 0, 0)
                    })
                    row.addView(c2, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                    row.addView(IconView(act, "chevron", 14, Ui.TEXT3))
                    inboxList.addView(row, LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
                    ).apply { bottomMargin = Ui.dp(act, 6) })
                }
            }
        }
    }

    private fun openFile(uri: Uri) {
        val mime = act.contentResolver.getType(uri) ?: "*/*"
        runCatching {
            act.startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            })
        }.onFailure { act.toast("手机里没有能打开这个格式的应用") }
    }

    // ------------------------------------------------------------------ 生命周期
    override fun onShow() {
        ensurePermission()
        loadAlbum()
        loadInbox()
        paintTab()
    }

    override fun onTick() {}

    private fun paintTab() {
        albumView.visibility = if (tab == 0) View.VISIBLE else View.GONE
        fileView.visibility = if (tab == 1) View.VISIBLE else View.GONE
        inboxView.visibility = if (tab == 2) View.VISIBLE else View.GONE
        segmented.select(tab)
        if (tab == 2) loadInbox()
    }

    private fun ensurePermission() {
        val needed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO)
        } else {
            arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
        }
        val missing = needed.filter {
            ContextCompat.checkSelfPermission(act, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            act.requestPermissions(missing.toTypedArray(), 21)
            albumEmpty.text = "允许读取相册后，这里会显示最近的图片和视频"
        }
    }

    private fun human(bytes: Long): String = when {
        bytes <= 0 -> "大小未知"
        bytes < 1024 -> "$bytes B"
        bytes < 1024 * 1024 -> "%.0f KB".format(bytes / 1024.0)
        bytes < 1024L * 1024 * 1024 -> "%.1f MB".format(bytes / 1024.0 / 1024)
        else -> "%.2f GB".format(bytes / 1024.0 / 1024 / 1024)
    }
}
