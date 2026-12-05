"""伴侣端配对服务：PC 生成二维码 / 配对码，手机扫码或输码后走局域网直连。

帧格式（大端）：
    [1B type][4B length][payload]
    type 1 = JSON 文本，2 = 视频帧（Annex-B），3 = 音频帧（ADTS/AAC），
    6 = 电脑声音 PCM（48 kHz / 16-bit / 立体声，20 ms 一块）

另外在同网段广播一个 UDP 发现端口：手机只知道 6 位配对码时，
先广播 {"t":"mirror-probe","code":...}，谁认这个码谁回自己的地址。
"""
from __future__ import annotations

import json
import os
import random
import secrets
import socket
import struct
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, QTimer, Signal

from ..paths import VERSION

T_JSON = 1
T_VIDEO = 2
T_AUDIO = 3
# 文件块：payload 首字节 0=开始(2B 名长 + 名 + 8B 大小) 1=数据 2=结束
T_FILE = 4
# 图片块：payload = 4B rid + 数据（相册取图走这条，不占视频通道）
T_IMAGE = 5
# 电脑 → 手机：系统声音 PCM，手机 AudioTrack 直接播放
T_PC_AUDIO = 6
FILE_CHUNK = 64 * 1024

HANDSHAKE_TIMEOUT = 20.0
UDP_PORT = 8789  # 输配对码时的局域网发现端口

# 广播节奏：3 秒一次，附加 0~0.6 秒随机抖动。
# 抖动是给"同一间屋子里开着好几台电脑"准备的——固定周期会让它们的包
# 在同一毫秒撞到一起，丢包率随台数上升；错开以后各自错峰。
BEACON_INTERVAL = 3.0
BEACON_JITTER = 0.6
# 一键连接的短令牌只在广播里出现，2 分钟作废，避免把长期口令摊在局域网上
QUICK_TOKEN_TTL = 120.0


def _safe_name(name: str) -> str:
    bad = '\\/:*?"<>|'
    out = "".join("_" if ch in bad else ch for ch in str(name or "photo.jpg"))
    return out[-96:] or "photo.jpg"


def _err_text(code: str) -> str:
    return {
        "no-sms-permission": "手机没给短信权限。到「设置 → 应用 → MirrorDeck → 权限」里允许短信，再重试",
        "no-media-permission": "手机没给照片权限。到「设置 → 应用 → MirrorDeck → 权限」里允许照片",
        "app-not-open": "手机上的 MirrorDeck 不在前台，先打开手机 App 再删除",
        "not-found": "手机上找不到这张照片",
        "busy": "手机正在忙，稍等一下再试",
    }.get(str(code), str(code))


def lan_ip() -> str:
    """取本机在局域网中的可用地址（不产生真实流量）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


@dataclass
class ClientInfo:
    name: str = "手机"
    model: str = ""
    width: int = 0
    height: int = 0
    codec: str = "h264"
    android: str = ""
    app_ver: str = ""
    # 手机端能力，逗号分隔；pc-audio 表示能接「手机作为扬声器」
    caps: str = ""
    address: str = ""
    connected_at: float = field(default_factory=time.time)
    # 手机端只是后台待命（没在投屏）：连接可以用来发手机控制，但绝不能
    # 当成投屏会话去建解码器、改首页状态。
    idle: bool = False


class PairServer(QObject):
    client_connected = Signal(object)  # ClientInfo
    client_disconnected = Signal()
    idle_connected = Signal(object)  # ClientInfo：手机只是在后台待命
    video_frame = Signal(bytes)
    camera_frame = Signal(bytes)
    camera_state = Signal(dict)
    audio_frame = Signal(bytes)
    message = Signal(dict)
    log = Signal(str)
    stats = Signal(int, int)  # fps, kbps
    file_received = Signal(str)  # 手机发来的文件保存路径
    # 文件传输进度：文件名、已完成字节、总字节、方向（up=电脑→手机，down=手机→电脑）
    file_progress = Signal(str, int, int, str)
    file_finished = Signal(str, bool, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.port = 8788
        self.token = secrets.token_hex(6)
        self.code = f"{secrets.randbelow(900000) + 100000}"
        # 手机点“断开连接”后要能直接重连：二维码 token 每两分钟会轮换，
        # 旧 token 在短时间内仍然放行，避免用户刚断开就被告知口令失效。
        self._recent_tokens: dict[str, float] = {}
        self.info = ClientInfo()
        self._sock: socket.socket | None = None
        self._conn: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._send_lock = threading.Lock()
        # 保留最近几帧而不是只留最后一帧：开头那几帧带着 SPS/PPS，
        # 一旦被丢掉，ffmpeg 就永远解不出画面（真机上就是这么"连上没画面"的）。
        self._video_q: deque[bytes] = deque(maxlen=3)
        self._first_frame: bytes | None = None
        self._want_first = False
        self._pending_audio: list[bytes] = []
        self._lock = threading.Lock()
        self._frames = 0
        self._bytes = 0
        # 手机相机推流：同一路连接上先发 camera 状态，再发 T_VIDEO 帧
        self.camera_on = False
        self._last_reason = ""
        self._last_stat = time.time()
        # 链路健康用：心跳说明"手机还活着"，视频帧说明"还有画面"。
        # 两者分开看才分得清"手机把后台杀了"和"手机在，但画面卡住了"。
        self.last_beat = 0.0
        self.last_video = 0.0
        # 手机端主动暂停：画面断是正常的，健康检查不能当成卡死
        self.paused_by_phone = False
        # 电脑问、手机答的短查询（短信列表、相册索引、取图）
        self._req_seq = 0
        self._waiting: dict[int, dict] = {}
        self._img: dict[int, dict] = {}
        # 正在接收的文件（手机 → 电脑）
        self._file_out = None
        self._file_path: Path | None = None
        self._file_name = ""
        self._file_bytes = 0
        self._file_total = 0
        self.udp_port = UDP_PORT
        self._udp: socket.socket | None = None
        self._udp_thread: threading.Thread | None = None
        # 广播里的身份：MAC 派生的稳定 id + 展示名，同名电脑也能分得开
        self.device_id = f"{socket.gethostname().lower()}-{uuid.getnode():012x}"
        # 手机列表里显示的名字，默认主机名，界面层可以改成用户设的名字
        self.display_name = socket.gethostname()
        # 允许附近手机"点一下就连接"：程序一运行就打开，广播里带的是
        # 两分钟一换的一次性令牌，不是长期口令。不想被连就停掉配对服务。
        self.discoverable = True
        self._quick_token = ""
        self._quick_born = 0.0
        self._ticker = QTimer(self)
        self._ticker.setInterval(8)
        self._ticker.timeout.connect(self._drain)

    # ------------------------------------------------------------- helpers
    def qr_payload(self) -> str:
        # 带上稳定的配对码：手机以后即使 token 轮换了，也能靠这个码免扫码重连。
        return f"mira://pair?h={lan_ip()}&p={self.port}&t={self.token}&c={self.code}&n={self.display_name}"

    def is_connected(self) -> bool:
        return self._conn is not None

    def rotate_token(self, new_code: bool = False) -> str:
        """换一套凭据。默认只换二维码 token，配对码保持不动——
        用户可能正对着屏幕数字一个个敲，两分钟一换会把人逼疯。"""
        # 正在投屏时轮换二维码，没有意义，还会让手机断开后的重连失效。
        if self._conn is not None and not new_code:
            return self.token
        self.token = secrets.token_hex(6)
        if new_code:
            self.code = f"{secrets.randbelow(900000) + 100000}"
        return self.token

    # --------------------------------------------------------------- serve
    def start(self, port: int | None = None) -> tuple[bool, str]:
        if self._running:
            return True, ""
        self.port = int(port or self.port)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", self.port))
            s.listen(2)
            s.settimeout(0.5)
        except OSError as exc:
            return False, f"端口 {self.port} 被占用或无权限：{exc}"
        self._sock = s
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        self._start_udp()
        self._ticker.start()
        self.log.emit(f"配对服务已启动 · {lan_ip()}:{self.port} · 发现端口 {self.udp_port}")
        return True, ""

    # ------------------------------------------------------------- 输码发现
    def _start_udp(self) -> None:
        """UDP 发现：手机只报了配对码时，用它把 IP 告诉手机。绑定失败不影响扫码。"""
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            except OSError:
                pass
            u.bind(("0.0.0.0", self.udp_port))
            u.settimeout(0.5)
        except OSError as exc:
            self.log.emit(f"发现端口 {self.udp_port} 绑定失败（{exc}），输配对码可能找不到这台电脑")
            return
        self._udp = u
        self._udp_thread = threading.Thread(target=self._udp_loop, daemon=True)
        self._udp_thread.start()

    def _udp_loop(self) -> None:
        # 除了被动应答，还主动每 3 秒（带抖动）广播一次"我在"。
        # 这样即使 Windows 防火墙挡了 UDP 入站（广播探测收不到），
        # 手机也能听到这声喊，拿到 IP 后走 TCP 验身。
        beacon_ip = lan_ip()
        beacon_born = time.monotonic()
        last_beacon = 0.0
        gap = BEACON_INTERVAL
        while self._running and self._udp:
            now = time.monotonic()
            if now - beacon_born > 8:
                beacon_ip, beacon_born = lan_ip(), now
            if now - last_beacon > gap:
                last_beacon = now
                gap = BEACON_INTERVAL + random.uniform(0.0, BEACON_JITTER)
                self._send_beacon(beacon_ip)
            try:
                data, addr = self._udp.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(data.decode("utf-8", "ignore"))
            except ValueError:
                continue
            if msg.get("t") != "mirror-probe":
                continue
            code = str(msg.get("code", "")).strip()
            if not code or code == self.code:
                # 空码 = 手机只是想看看附近有谁，直接回一张名片
                payload = {
                    "t": "mirror-here",
                    "id": self.device_id,
                    "name": self.display_name,
                    "ip": lan_ip(),
                    "port": self.port,
                    "proto": 1,
                }
                if self.discoverable:
                    payload["open"] = 1
                    payload["token"] = self._quick()
            else:
                # 明确回一个"码不对"，手机才知道是码错了而不是没人在线
                payload = {"t": "mirror-deny", "reason": "code", "id": self.device_id}
            try:
                self._udp.sendto(json.dumps(payload).encode(), addr)
            except OSError:
                pass

    def _quick(self) -> str:
        """给广播用的一次性令牌，2 分钟一换。"""
        now = time.time()
        if not self._quick_token or now - self._quick_born > QUICK_TOKEN_TTL:
            self._quick_token = secrets.token_hex(8)
            self._quick_born = now
        return self._quick_token

    def _quick_ok(self, token: str) -> bool:
        return bool(token) and token == self._quick_token and (
            time.time() - self._quick_born <= QUICK_TOKEN_TTL
        )

    @staticmethod
    def _broadcast_targets(primary: str) -> list[str]:
        """255.255.255.255 + 本机每块网卡所在子网的广播地址。

        只发全局广播时，接了有线和无线两块网卡、或者路由表偏向某个接口的
        机器，另一个网段的手机就永远收不到；所以逐网卡补一遍。
        """
        ips = {primary}
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ips.add(info[4][0])
        except OSError:
            pass
        targets = {"255.255.255.255"}
        for ip in ips:
            if not ip or ip.startswith("127."):
                continue
            try:
                targets.add(ip.rsplit(".", 1)[0] + ".255")
            except (AttributeError, ValueError):
                pass
        return sorted(targets)

    def _send_beacon(self, ip: str) -> None:
        """向局域网喊一声"我在"：报名字、地址、端口，可选带一个一分钟级的令牌。"""
        data = {
            "t": "mirror-beacon",
            "id": self.device_id,
            "name": self.display_name,
            "ip": ip,
            "port": self.port,
            "proto": 1,
        }
        if self.discoverable:
            data["open"] = 1
            data["token"] = self._quick()
        payload = json.dumps(data).encode()
        for target in self._broadcast_targets(ip):
            try:
                self._udp.sendto(payload, (target, self.udp_port))
            except OSError:
                pass

    def stop(self) -> None:
        self._running = False
        self._ticker.stop()
        self._close_conn()
        self._quick_token = ""
        self._quick_born = 0.0
        if self._udp:
            try:
                self._udp.close()
            except OSError:
                pass
            self._udp = None
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        self.log.emit("配对服务已停止")

    # ---------------------------------------------------------------- loop
    def _accept_loop(self) -> None:
        while self._running and self._sock:
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._running:
                    break
                # 监听套接字自己坏掉时自救一次，否则后面扫码全部石沉大海
                self.log.emit(f"配对监听异常（{exc}），正在重新绑定端口…")
                if not self._rebind():
                    self._running = False
                continue
            # 新连接优先，但先做握手：手机端「后台待命」的空连接不能把
            # 正在投屏的会话顶掉（两者抢连接时投屏优先）
            try:
                self._serve(conn, addr)
            except Exception as exc:  # 任何意外都不能把接收线程带走
                self.log.emit(f"连接处理异常：{type(exc).__name__}: {exc}")
                try:
                    conn.close()
                except OSError:
                    pass

    def _rebind(self) -> bool:
        old = self._sock
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", self.port))
            s.listen(2)
            s.settimeout(0.5)
        except OSError as exc:
            self.log.emit(f"重新绑定 {self.port} 失败：{exc}")
            return False
        self._sock = s
        if old:
            try:
                old.close()
            except OSError:
                pass
        self.log.emit(f"配对服务已恢复 · {lan_ip()}:{self.port}")
        return True

    def _serve(self, conn: socket.socket, addr) -> None:
        conn.settimeout(HANDSHAKE_TIMEOUT)
        prev_conn = self._conn
        if not self._handshake(
            conn, addr, reject_idle=prev_conn is not None and not prev.idle
        ):
            try:
                conn.close()
            except OSError:
                pass
            return
        # 新连接优先：旧会话先断开，但它稍后触发的 disconnected 不会再影响新会话
        self._close_conn()
        try:
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if hasattr(socket, "SIO_KEEPALIVE_VALS"):
                conn.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 5000, 3000))
        except OSError:
            pass
        conn.settimeout(20)
        self._conn = conn
        self._reset_requests()
        self._last_reason = ""
        self.camera_on = False
        self.last_beat = time.monotonic()
        self.last_video = time.monotonic()
        with self._lock:
            self._video_q.clear()
            self._pending_audio.clear()
            self._first_frame = None
            self._want_first = True
        if self.info.idle:
            # 只是后台待命：不拉起投屏界面，但 _conn 已经挂上，手机控制能用
            self.idle_connected.emit(self.info)
            self.log.emit(f"手机端后台待命已连接：{self.info.name} · {addr[0]}")
        else:
            self.client_connected.emit(self.info)
            self.log.emit(f"手机已连接：{self.info.name} · {addr[0]}")
        try:
            self._read_loop(conn)
        except Exception as exc:
            self._last_reason = f"{type(exc).__name__}: {exc}"
        finally:
            still_current = self._conn is conn
            if still_current:
                self._conn = None
            try:
                conn.close()
            except OSError:
                pass
            if still_current:
                if self.camera_on:
                    self.camera_on = False
                    self.camera_state.emit({"t": "camera", "state": "off", "reason": "disconnected"})
                if not self.info.idle:
                    self.client_disconnected.emit()
                reason = self._last_reason or "未知原因"
                self.log.emit(f"手机已断开 · {reason}")

    def _handshake(self, conn: socket.socket, addr, reject_idle: bool = False) -> bool:
        try:
            head = self._recv_exact(conn, 5)
            if not head:
                return False
            ftype, length = struct.unpack(">BI", head)
            if ftype != T_JSON or length > 65536:
                return False
            payload = self._recv_exact(conn, length)
            if not payload:
                return False
            msg = json.loads(payload.decode("utf-8"))
        except (OSError, ValueError, struct.error):
            return False
        if msg.get("t") != "hello":
            return False
        token = str(msg.get("token", "")).strip()
        code = str(msg.get("code", "")).strip()
        token_ok = bool(token) and (token == self.token or self._quick_ok(token))
        if not token_ok and token:
            # token 轮换后的宽限期：手机断开会话时手里还是上一个 token。
            seen = self._recent_tokens.get(token, 0.0)
            if seen and time.monotonic() - seen < 30 * 60:
                token_ok = True
            elif seen:
                self._recent_tokens.pop(token, None)
        code_ok = bool(code) and code == self.code
        if not (token_ok or code_ok):
            why = "code" if code else "token"
            self._send(conn, T_JSON, json.dumps({"t": "reject", "reason": why}).encode())
            self.log.emit(
                f"配对码校验失败，拒绝来自 {addr[0]} 的连接"
                if why == "code"
                else f"二维码口令失效，拒绝来自 {addr[0]} 的连接"
            )
            return False
        if code_ok and not token_ok:
            self.log.emit(f"手机用配对码接入 · {addr[0]}")
        if token:
            self._recent_tokens[token] = time.monotonic()
            # 只留最近几条，别让长时间运行攒一堆旧口令。
            if len(self._recent_tokens) > 8:
                for old in sorted(self._recent_tokens, key=self._recent_tokens.get)[:-8]:
                    self._recent_tokens.pop(old, None)
        info = ClientInfo(
            name=str(msg.get("name", "手机"))[:40],
            model=str(msg.get("model", ""))[:60],
            width=int(msg.get("w", 0) or 0),
            height=int(msg.get("h", 0) or 0),
            codec=str(msg.get("codec", "h264")),
            android=str(msg.get("android", "")),
            app_ver=str(msg.get("ver", "")),
            caps=str(msg.get("cap", "")),
            address=addr[0],
            idle=bool(msg.get("idle")),
        )
        if reject_idle and info.idle:
            # 正在投屏，后台待命的空连接直接让路，连 welcome 都不发
            return False
        self.info = info
        self._send(
            conn,
            T_JSON,
            json.dumps(
                {
                    "t": "welcome",
                    "ok": True,
                    "session": secrets.token_hex(4),
                    "server": socket.gethostname(),
                    "proto": 1,
                }
            ).encode(),
        )
        return True

    def _read_loop(self, conn: socket.socket) -> None:
        while self._running:
            head = self._recv_exact(conn, 5)
            if not head:
                return
            ftype, length = struct.unpack(">BI", head)
            if length <= 0 or length > 16 * 1024 * 1024:
                self._last_reason = f"帧长度异常（type={ftype} len={length}），码流可能已错帧"
                return
            payload = self._recv_exact(conn, length)
            if not payload:
                self._last_reason = "读取帧内容时连接中断"
                return
            if ftype == T_VIDEO:
                self.last_video = time.monotonic()
                if self.camera_on:
                    # 相机流不走投屏那条解码队列，直接交给相机窗口
                    self.camera_frame.emit(payload)
                    self._bytes += length
                    continue
                with self._lock:
                    if self._want_first:
                        # 这一帧几乎必然带着 SPS/PPS，绝不能丢
                        self._first_frame = payload
                        self._want_first = False
                    else:
                        self._video_q.append(payload)
                self._frames += 1
                self._bytes += length
            elif ftype == T_AUDIO:
                with self._lock:
                    # 网络线程只负责收，UI 线程每 8ms 取一次。这里留 64 包
                    # （PCM 10ms 一包，约 640ms）兜住界面偶尔的卡顿；真正
                    # 的延迟由 AudioPlayer 的抖动缓冲裁，不在这里丢包。
                    if len(self._pending_audio) >= 64:
                        self._pending_audio.pop(0)
                    self._pending_audio.append(payload)
            elif ftype == T_FILE:
                self._on_file_frame(payload)
            elif ftype == T_IMAGE:
                self._on_image_chunk(payload)
            elif ftype == T_JSON:
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except ValueError:
                    continue
                if self._handle_reply(msg):
                    continue
                if msg.get("t") == "bye":
                    return
                if msg.get("t") in ("ping", "beat"):
                    # 心跳只用来判断手机端还活着，不往 UI 抛；
                    # ping 带时间戳时回一个 pong，手机端据此显示链路延迟。
                    self.last_beat = time.monotonic()
                    if msg.get("t") == "ping" and msg.get("ts"):
                        self.send_json({"t": "pong", "ts": msg.get("ts")})
                    continue
                if msg.get("t") == "pause":
                    self.paused_by_phone = bool(msg.get("on"))
                    self.message.emit(msg)
                    continue
                if msg.get("t") == "camera":
                    state = str(msg.get("state", ""))
                    self.camera_on = state in ("on", "switch")
                    self.camera_state.emit(msg)
                    continue
                if msg.get("t") in ("w", "start"):
                    self.info.width = int(msg.get("w", self.info.width) or 0)
                    self.info.height = int(msg.get("h", self.info.height) or 0)
                    self.info.codec = str(msg.get("codec", self.info.codec))
                self.message.emit(msg)

    # ------------------------------------------------------- 请求 / 应答
    # 短信、相册这批命令是 1.5.0 才有的，旧版手机会当成没听见
    LIB_MIN_VER = "1.5.0"

    def request(self, t: str, timeout: float = 8.0, **params) -> dict:
        """向手机发一条查询，等它回同 rid 的 JSON。失败抛 RuntimeError。"""
        try:
            box = self._ask(t, timeout, **params)
        except TimeoutError:
            ver = self.info.app_ver or "1.4.x"
            raise TimeoutError(
                f"手机没有回应（手机端 App 版本 {ver}）。短信、照片需要手机端 1.5.0 以上，"
                f"请安装 dist\\MirrorDeck-v{VERSION}.apk 后重新连接"
            ) from None
        msg = box.get("msg") or {}
        err = msg.get("err")
        if err:
            raise RuntimeError(_err_text(err))
        return msg

    def _ask(self, t: str, timeout: float, extra: dict | None = None, **params) -> dict:
        conn = self._conn
        if conn is None:
            raise RuntimeError("手机没有连接")
        with self._lock:
            self._req_seq += 1
            rid = self._req_seq
        box: dict = {"ev": threading.Event(), "msg": None}
        if extra:
            box.update(extra)
        self._waiting[rid] = box
        payload = json.dumps({"t": t, "rid": rid, **params}).encode("utf-8")
        if not self._send(conn, T_JSON, payload):
            self._waiting.pop(rid, None)
            raise RuntimeError("命令发送失败")
        if not box["ev"].wait(timeout):
            self._waiting.pop(rid, None)
            self._abort_photo(rid)
            raise TimeoutError("手机没有在规定时间内回应")
        return box

    def fetch_photo(self, pid: str, name: str, save_dir) -> Path:
        """按相册 id 从手机取回原图，落到 save_dir。"""
        folder = Path(save_dir)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{pid}_{_safe_name(name)}"
        if target.exists() and target.stat().st_size > 0:
            return target
        box = self._ask(
            "photo-get",
            90.0,
            {"target": str(target)},
            id=pid,
            name=name,
        )
        msg = box.get("msg") or {}
        if msg.get("err"):
            raise RuntimeError(_err_text(msg["err"]))
        path = msg.get("path") or ""
        if not path or not Path(path).exists():
            raise RuntimeError("照片没有传完整")
        return Path(path)

    def _handle_reply(self, msg: dict) -> bool:
        """带 rid 的消息在这里消化，不再往 UI 抛。"""
        try:
            rid = int(msg.get("rid", 0) or 0)
        except (TypeError, ValueError):
            return False
        if not rid:
            return False
        t = str(msg.get("t", ""))
        if t == "photo-head":
            self._open_photo(rid, msg)
            return True
        if t == "photo-end":
            st = self._img.pop(rid, None)
            path = ""
            if st and st.get("fh") is not None:
                try:
                    st["fh"].close()
                except OSError:
                    pass
                path = str(st.get("path") or "")
            box = self._waiting.pop(rid, None)
            if box is not None:
                msg.setdefault("path", path)
                box["msg"] = msg
                box["ev"].set()
            else:
                self._abort_photo(rid)
            return True
        box = self._waiting.get(rid)
        if box is None:
            return True  # 迟到的回复，丢掉
        self._waiting.pop(rid, None)
        box["msg"] = msg
        box["ev"].set()
        return True

    def _open_photo(self, rid: int, msg: dict) -> None:
        box = self._waiting.get(rid) or {}
        target = box.get("target") or ""
        if not target:
            self._img[rid] = {"fh": None, "path": None}
            return
        try:
            path = Path(target)
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = path.open("wb")
        except OSError as exc:
            self.log.emit(f"无法写入照片缓存：{exc}")
            self._img[rid] = {"fh": None, "path": None}
            return
        self._img[rid] = {"fh": fh, "path": path, "total": int(msg.get("size", 0) or 0)}

    def _on_image_chunk(self, payload: bytes) -> None:
        if len(payload) < 5:
            return
        rid = int.from_bytes(payload[:4], "big")
        st = self._img.get(rid)
        if not st or st.get("fh") is None:
            return
        try:
            st["fh"].write(payload[4:])
        except OSError as exc:
            self.log.emit(f"写照片失败：{exc}")
            self._abort_photo(rid)

    def _abort_photo(self, rid: int) -> None:
        st = self._img.pop(rid, None)
        if not st:
            return
        fh = st.get("fh")
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
        path = st.get("path")
        if path:
            try:
                Path(path).unlink()
            except OSError:
                pass

    def _reset_requests(self) -> None:
        for rid in list(self._waiting):
            box = self._waiting.pop(rid)
            box["msg"] = {"err": "连接已断开"}
            box["ev"].set()

    # ------------------------------------------------------------- files
    def receive_dir(self) -> Path:
        base = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        root = Path(base) if base else Path.home() / "Downloads"
        target = root / "MirrorDeck"
        target.mkdir(parents=True, exist_ok=True)
        return target

    def _on_file_frame(self, payload: bytes) -> None:
        if not payload:
            return
        sub = payload[0]
        if sub == 0:
            self._close_file(emit=False)
            name_len = int.from_bytes(payload[1:3], "big")
            name = payload[3: 3 + name_len].decode("utf-8", "replace") or "文件"
            total = int.from_bytes(payload[3 + name_len: 3 + name_len + 8], "big")
            safe = name.replace("/", "_").replace("\\", "_")
            folder = self.receive_dir()
            target = folder / safe
            stem, suffix = target.stem, target.suffix
            n = 1
            while target.exists():
                target = folder / f"{stem} ({n}){suffix}"
                n += 1
            try:
                self._file_out = target.open("wb")
                self._file_path = target
                self._file_name = target.name
                self._file_bytes = 0
                self._file_total = total
                self.log.emit(f"正在接收「{target.name}」（{total / 1024 / 1024:.1f} MB）")
                self.file_progress.emit(target.name, 0, total, "down")
            except OSError as exc:
                self._file_out = None
                self.log.emit(f"无法保存文件：{exc}")
                self.file_finished.emit(safe, False, f"无法保存文件：{exc}", "down")
        elif sub == 1:
            out = self._file_out
            if out is None:
                return
            try:
                out.write(payload[1:])
                self._file_bytes += len(payload) - 1
                self.file_progress.emit(self._file_name, self._file_bytes, self._file_total, "down")
            except OSError as exc:
                self.log.emit(f"写文件失败：{exc}")
                name = self._file_name
                self._close_file(emit=False)
                self.file_finished.emit(name, False, f"写文件失败：{exc}", "down")
        elif sub == 2:
            path = self._file_path
            name = self._file_name
            size = self._file_bytes
            total = self._file_total
            self._close_file(emit=False)
            if path is not None:
                self.log.emit(f"已收到「{name}」（{size / 1024 / 1024:.1f} MB）· {path}")
                self.file_progress.emit(name, size, max(total, size), "down")
                self.file_received.emit(str(path))
                self.file_finished.emit(name, True, str(path), "down")

    def _close_file(self, emit: bool) -> None:
        out, self._file_out = self._file_out, None
        if out is not None:
            try:
                out.close()
            except OSError:
                pass
        self._file_path = None
        self._file_name = ""
        self._file_bytes = 0
        self._file_total = 0

    def send_file(self, path: str) -> bool:
        """电脑 → 手机：文件走同一条 TCP，手机端落到「下载 / MirrorDeck」。"""
        if not self.is_connected():
            return False
        threading.Thread(target=self._send_file_worker, args=(path,), daemon=True).start()
        return True

    def _send_file_worker(self, path: str) -> None:
        conn = self._conn
        name = os.path.basename(path)
        if conn is None:
            self.file_finished.emit(name, False, "连接已断开", "up")
            return
        try:
            size = os.path.getsize(path)
            raw = name.encode("utf-8")
            head = bytes([0]) + struct.pack(">H", len(raw)) + raw + struct.pack(">Q", size)
            if not self._send(conn, T_FILE, head):
                self.file_finished.emit(name, False, "连接已断开", "up")
                return
            self.file_progress.emit(name, 0, size, "up")
            sent = 0
            with open(path, "rb") as fh:
                while True:
                    chunk = fh.read(FILE_CHUNK)
                    if not chunk:
                        break
                    if not self._send(conn, T_FILE, b"\x01" + chunk):
                        self.file_finished.emit(name, False, "发送中断", "up")
                        return
                    sent += len(chunk)
                    self.file_progress.emit(name, sent, size, "up")
            if not self._send(conn, T_FILE, b"\x02"):
                self.file_finished.emit(name, False, "发送中断", "up")
                return
            self.file_progress.emit(name, size, size, "up")
            self.log.emit(f"已发送「{name}」到手机（{sent / 1024 / 1024:.1f} MB）")
            self.file_finished.emit(name, True, "", "up")
        except OSError as exc:
            self.log.emit(f"发送文件失败：{exc}")
            self.file_finished.emit(name, False, str(exc), "up")

    # ------------------------------------------------------------- deliver
    def _drain(self) -> None:
        with self._lock:
            first, self._first_frame = self._first_frame, None
            videos = list(self._video_q)
            self._video_q.clear()
            audio, self._pending_audio = self._pending_audio, []
        # 先把音频交给播放器，再喂视频：视频帧多的时候，别让解码排队
        # 把这一小段 PCM 压在后面，声音就会一顿一顿的。
        for chunk in audio:
            self.audio_frame.emit(chunk)
        if first:
            self.video_frame.emit(first)
        for video in videos:
            self.video_frame.emit(video)
        now = time.time()
        if now - self._last_stat >= 1.0:
            kbps = int(self._bytes * 8 / 1000 / max(0.001, now - self._last_stat))
            self.stats.emit(self._frames, kbps)
            self._frames = 0
            self._bytes = 0
            self._last_stat = now

    # --------------------------------------------------------------- write
    def send_json(self, data: dict) -> bool:
        return self._send(self._conn, T_JSON, json.dumps(data).encode("utf-8"))

    def send_touch(self, action: str, x: float, y: float) -> None:
        self.send_json({"t": "touch", "a": action, "x": round(x, 4), "y": round(y, 4)})

    def send_key(self, key: str) -> None:
        self.send_json({"t": "key", "k": key})

    def send_clipboard(self, text: str) -> None:
        self.send_json({"t": "clip", "text": text[:100000]})

    def send_pc_audio(self, pcm: bytes) -> bool:
        """电脑声音 PCM → 手机扬声器；失败返回 False，让上层停掉采集。"""
        return self._send(self._conn, T_PC_AUDIO, pcm)

    def set_phone_audio_local(self, on: bool) -> bool:
        """手机自己的声音留在手机扬声器（true）或回到采集/静音（false）。"""
        return self.send_json({"t": "phone-audio", "on": bool(on)})

    def send_config(self, hd: dict) -> None:
        self.send_json({"t": "config", **hd})

    def send_cinema(self, cinema: dict) -> None:
        """观影向的推流参数：VFR / HDR / 低码率去块，手机端按能力取舍。"""
        self.send_json({
            "t": "cinema",
            "vfr": bool(cinema.get("vfr", True)),
            "hdr": bool(cinema.get("hdr", False)),
            "denoise": str(cinema.get("denoise", "off")),
        })

    def _send(self, conn: socket.socket | None, ftype: int, payload: bytes) -> bool:
        if conn is None:
            return False
        try:
            with self._send_lock:
                conn.sendall(struct.pack(">BI", ftype, len(payload)) + payload)
            return True
        except OSError:
            return False

    # ---------------------------------------------------------------- util
    def _recv_exact(self, conn: socket.socket, n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            try:
                chunk = conn.recv(n - len(buf))
            except socket.timeout:
                self._last_reason = "等了 20 秒没有收到手机的帧（手机端可能已停止推流）"
                return None
            except OSError as exc:
                self._last_reason = f"连接被重置：{exc}"
                return None
            if not chunk:
                self._last_reason = "手机端关闭了连接"
                return None
            buf.extend(chunk)
        return bytes(buf)

    def _close_conn(self) -> None:
        self._close_file(emit=False)
        self._reset_requests()
        for rid in list(self._img):
            self._abort_photo(rid)
        self.paused_by_phone = False
        conn, self._conn = self._conn, None
        if conn:
            try:
                conn.close()
            except OSError:
                pass
