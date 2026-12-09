"""旧版 Word（.doc，OLE2 复合文档）的只读文本提取。

`.doc` 不是 zip + XML，而是 **OLE2 复合文档**：里面是一堆"流"，正文在 `WordDocument`
流的 piece table 里（可能还有中文双字节、压缩单字节两种编码混排）。纯标准库解析分三步：

1. **读 OLE 容器**：header → FAT 链 → 目录项 →（小流走 MiniFAT）；
2. **读 FIB**：`WordDocument` 开头的 File Information Block，取 `fWhichTblStm`（决定用
   `0Table` 还是 `1Table`）和 `fcClx/lcbClx`（piece table 的位置）；
3. **拼正文**：Table 流里的 PlcPcd 给出一组 (CP, FC) 片段，逐段按"压缩/Unicode"解码。

## 能拿到什么

只有**纯文本与段落**。样式、图片、页眉页脚、批注都不解析 —— 目标是"能看内容"，
不是还原排版。表格里的单元格会被 `\\x07` 分隔，转成制表符后仍能看出结构。

## 与 docx 的关系

`.docx` 走 `services` 里的 OOXML 解析；本模块只管 `.doc`。
先看魔数：以 `PK` 开头的是被改名成 .doc 的 docx，会在调用方回退处理。
"""
from __future__ import annotations

import logging
import struct

logger = logging.getLogger(__name__)

#: OLE 复合文档魔数
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
#: FAT 链结束标记
_END_OF_CHAIN = 0xFFFFFFFE
#: 空闲扇区
_FREE = 0xFFFFFFFF
#: 小流默认阈值
_MINI_CUTOFF_DEFAULT = 4096
#: FIB 里 fcClx/lcbClx 的位置（FibRgFcLcb97 第 33 组）
_FC_CLX_OFFSET = 0x01A2
_LCB_CLX_OFFSET = 0x01A6


class OleError(Exception):
    """不是合法的 OLE 文档，或结构损坏。"""


class _OleReader:
    """最小可用的 OLE2 读取器：只做"按名字取流"。"""

    def __init__(self, data: bytes):
        if len(data) < 512 or not data.startswith(OLE_MAGIC):
            raise OleError("不是 OLE2 复合文档")
        self.data = data
        self.sector_shift = struct.unpack_from("<H", data, 0x1E)[0]
        self.sector_size = 1 << self.sector_shift
        self.mini_shift = struct.unpack_from("<H", data, 0x20)[0]
        self.mini_size = 1 << self.mini_shift
        self.fat_count = struct.unpack_from("<I", data, 0x2C)[0]
        self.dir_start = struct.unpack_from("<I", data, 0x30)[0]
        self.mini_cutoff = struct.unpack_from("<I", data, 0x38)[0] or _MINI_CUTOFF_DEFAULT
        self.mini_fat_start = struct.unpack_from("<I", data, 0x3C)[0]
        self.mini_fat_count = struct.unpack_from("<I", data, 0x40)[0]
        self.difat_start = struct.unpack_from("<I", data, 0x44)[0]
        self.difat_count = struct.unpack_from("<I", data, 0x48)[0]

        self.fat = self._read_fat()
        self.entries = self._read_directory()
        self.mini_fat = self._read_mini_fat()
        self.mini_stream = self._read_mini_stream()

    # -- 扇区 -----------------------------------------------------------
    def _sector(self, index: int) -> bytes:
        offset = (index + 1) * self.sector_size
        if offset + self.sector_size > len(self.data):
            # 末尾扇区可能不满，按实际长度截断（容忍轻微截断的文件）
            return self.data[offset:]
        return self.data[offset : offset + self.sector_size]

    def _chain(self, start: int) -> list[int]:
        chain: list[int] = []
        current = start
        seen: set[int] = set()
        while current not in (_END_OF_CHAIN, _FREE) and current < 0xFFFFFFFA:
            if current in seen or len(chain) > 1_000_000:  # 防御环状 FAT
                break
            seen.add(current)
            chain.append(current)
            current = self.fat[current] if current < len(self.fat) else _END_OF_CHAIN
        return chain

    def _read_chain(self, start: int, size: int | None = None) -> bytes:
        chunks = [self._sector(index) for index in self._chain(start)]
        payload = b"".join(chunks)
        return payload[:size] if size is not None else payload

    # -- FAT / 目录 -----------------------------------------------------
    def _read_fat(self) -> list[int]:
        sectors: list[int] = []
        # 前 109 个 FAT 扇区号直接写在 header 里
        for index in range(109):
            value = struct.unpack_from("<I", self.data, 0x4C + index * 4)[0]
            if value in (_FREE, _END_OF_CHAIN):
                break
            sectors.append(value)
        # 超出 109 的走 DIFAT 扇区
        next_difat = self.difat_start
        guard = 0
        while next_difat not in (_FREE, _END_OF_CHAIN) and guard < self.difat_count:
            block = self._sector(next_difat)
            slots = self.sector_size // 4 - 1  # 最后一个槽是下一个 DIFAT 扇区
            for index in range(slots):
                value = struct.unpack_from("<I", block, index * 4)[0]
                if value not in (_FREE, _END_OF_CHAIN):
                    sectors.append(value)
            next_difat = struct.unpack_from("<I", block, slots * 4)[0]
            guard += 1

        fat: list[int] = []
        for sector in sectors[: max(self.fat_count, len(sectors))]:
            block = self._sector(sector)
            count = len(block) // 4
            fat.extend(struct.unpack_from(f"<{count}I", block, 0))
        return fat

    def _read_directory(self) -> dict[str, dict]:
        raw = self._read_chain(self.dir_start)
        entries: dict[str, dict] = {}
        for offset in range(0, len(raw) - 127, 128):
            name_len = struct.unpack_from("<H", raw, offset + 0x40)[0]
            if name_len < 2:
                continue
            name = raw[offset : offset + name_len - 2].decode("utf-16-le", errors="ignore")
            obj_type = raw[offset + 0x42]
            start = struct.unpack_from("<I", raw, offset + 0x74)[0]
            size = struct.unpack_from("<Q", raw, offset + 0x78)[0]
            if obj_type not in (1, 2, 5):
                continue
            entries[name] = {"type": obj_type, "start": start, "size": size}
        return entries

    def _read_mini_fat(self) -> list[int]:
        if self.mini_fat_count == 0 or self.mini_fat_start >= 0xFFFFFFFA:
            return []
        raw = self._read_chain(self.mini_fat_start)
        count = len(raw) // 4
        return list(struct.unpack_from(f"<{count}I", raw, 0))

    def _read_mini_stream(self) -> bytes:
        root = next((item for item in self.entries.values() if item["type"] == 5), None)
        if root is None:
            return b""
        return self._read_chain(root["start"], root["size"])

    # -- 对外 -----------------------------------------------------------
    def read_stream(self, name: str) -> bytes:
        entry = self.entries.get(name)
        if entry is None:
            raise OleError(f"缺少流：{name}")
        size = entry["size"]
        if size < self.mini_cutoff:
            # 小流在 mini stream 里，按 64 字节一个 mini 扇区串起来
            chunks: list[bytes] = []
            current = entry["start"]
            seen: set[int] = set()
            while current not in (_END_OF_CHAIN, _FREE) and current < len(self.mini_fat):
                if current in seen:
                    break
                seen.add(current)
                offset = current * self.mini_size
                chunks.append(self.mini_stream[offset : offset + self.mini_size])
                current = self.mini_fat[current]
            return b"".join(chunks)[:size]
        return self._read_chain(entry["start"], size)


_SPECIAL = {
    "\r": "\n",  # 段落结束
    "\x0b": "\n",  # 手动换行
    "\x0c": "\n",  # 分页
    "\x07": "\t",  # 单元格/行结束
    "\x1e": "-",  # 不间断连字符
    "\x1f": "",  # 可选连字符
}


def _clean(text: str) -> str:
    """把 Word 的控制字符换成人能读的东西，并去掉域代码外壳。"""
    out: list[str] = []
    field_depth = 0
    for char in text:
        code = ord(char)
        if code == 0x13:  # 域开始
            field_depth += 1
            continue
        if code == 0x14:  # 域分隔（后面是域结果）
            if field_depth:
                field_depth -= 1
            continue
        if code == 0x15:  # 域结束
            continue
        if field_depth:
            continue  # 域指令不要，只要结果
        if char in _SPECIAL:
            out.append(_SPECIAL[char])
        elif code < 0x20 and char not in "\n\t":
            continue
        else:
            out.append(char)
    return "".join(out)


def _extract_text(word: bytes, table: bytes) -> str:
    """按 piece table 拼出正文。"""
    if len(word) < _FC_CLX_OFFSET + 8:
        raise OleError("WordDocument 流过短")

    flags = struct.unpack_from("<H", word, 0x0A)[0]
    fc_clx = struct.unpack_from("<I", word, _FC_CLX_OFFSET)[0]
    lcb_clx = struct.unpack_from("<I", word, _LCB_CLX_OFFSET)[0]
    if lcb_clx == 0 or fc_clx == 0 or fc_clx + lcb_clx > len(table):
        raise OleError("piece table 位置非法")

    blob = table[fc_clx : fc_clx + lcb_clx]
    # 跳过 clxt=0x01 的 Prc 段，直到 clxt=0x02 的 Pcdt
    offset = 0
    while offset < len(blob):
        marker = blob[offset]
        if marker == 0x01:
            if offset + 3 > len(blob):
                break
            size = struct.unpack_from("<H", blob, offset + 1)[0]
            offset += 3 + size
        elif marker == 0x02:
            if offset + 5 > len(blob):
                break
            size = struct.unpack_from("<I", blob, offset + 1)[0]
            plc = blob[offset + 5 : offset + 5 + size]
            return _read_pieces(word, plc)
        else:
            break
    raise OleError("未找到 piece table")

    _ = flags  # 仅用于调试（fWhichTblStm 由调用方决定 table 流）


def _read_pieces(word: bytes, plc: bytes) -> str:
    """PlcPcd：n+1 个 CP（4 字节）+ n 个 PCD（8 字节）。"""
    if len(plc) < 16:
        return ""
    count = (len(plc) - 4) // 12
    if count <= 0:
        return ""

    cps = struct.unpack_from(f"<{count + 1}I", plc, 0)
    pcd_offset = (count + 1) * 4
    chunks: list[str] = []
    for index in range(count):
        char_count = cps[index + 1] - cps[index]
        if char_count <= 0:
            continue
        fc = struct.unpack_from("<I", plc, pcd_offset + index * 8 + 2)[0]
        compressed = bool(fc & 0x40000000)
        real_fc = fc & 0x3FFFFFFF
        if compressed:
            real_fc //= 2  # 压缩片段里 fc 是"字符偏移"，要折半才是字节偏移
            raw = word[real_fc : real_fc + char_count]
            chunks.append(raw.decode("cp1252", errors="replace"))
        else:
            raw = word[real_fc : real_fc + char_count * 2]
            chunks.append(raw.decode("utf-16-le", errors="replace"))
    return _clean("".join(chunks))


def looks_like_ole(data: bytes) -> bool:
    return data.startswith(OLE_MAGIC)


def extract_doc(path) -> list[dict]:
    """提取 .doc 正文，返回与 docx 一致的 blocks 结构。

    失败抛 `OleError`，由调用方决定怎么提示用户。
    """
    with open(path, "rb") as handle:
        data = handle.read()

    reader = _OleReader(data)
    try:
        word = reader.read_stream("WordDocument")
    except OleError:
        raise OleError("不是 Word 文档（缺少 WordDocument 流）")

    # fWhichTblStm（bit 9）：0 → 0Table，1 → 1Table
    flags = struct.unpack_from("<H", word, 0x0A)[0] if len(word) > 0x0C else 0
    table_name = "1Table" if flags & 0x0200 else "0Table"
    try:
        table = reader.read_stream(table_name)
    except OleError:
        table = reader.read_stream("0Table" if table_name == "1Table" else "1Table")

    text = _extract_text(word, table)
    blocks: list[dict] = []
    for line in text.split("\n"):
        blocks.append({"type": "paragraph", "text": line.rstrip("\t")})
    while blocks and not blocks[-1]["text"].strip():
        blocks.pop()
    return blocks
