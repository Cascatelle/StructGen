"""SGBMAP02 容器的构建与只读解析；供生成器、查询器和审计工具共用。"""
from collections import defaultdict
import hashlib
import re
import struct
import zlib

MAGIC = b'SGBMAP02'
HEADER_SIZE = 64
SECTION_SIZE = 40
LIMIT = 32 << 20
HEADER = struct.Struct('<8sHHIIIQQQIIQ')
SECTION = struct.Struct('<IIQQQII')
TABLE_ENTRY = struct.Struct('<32sQIIIIII')
GROUP_ENTRY = struct.Struct('<8sQIIII')

SEC_MANIFEST, SEC_TABLE_DIR, SEC_TABLE_MAPS, SEC_GROUP_DIR, SEC_GROUP_DATA = 1, 2, 3, 4, 5
STATUS_TO_CODE = {'candidate': 1, 'rail': 2, 'unmapped': 3, 'context_required': 4,
                  'filtered': 5, 'dropped': 6}
CODE_TO_STATUS = {value: key for key, value in STATUS_TO_CODE.items()}
ORIGIN_TO_CODE = {'': 0, 'default': 1, 'legacy': 2, 'context': 3}
CODE_TO_ORIGIN = {value: key for key, value in ORIGIN_TO_CODE.items()}


def group_key(key):
    if re.fullmatch(r'\d+:\d+', key):
        return 'legacy:id:' + key.split(':', 1)[0]
    return key.split('[', 1)[0]


def group_rows(values):
    groups = defaultdict(list)
    for key, row in values.items():
        groups[group_key(key)].append((key, tuple(row)))
    return {name: sorted(rows) for name, rows in sorted(groups.items())}


def encode_group(rows):
    rows = sorted(rows)
    out = bytearray(struct.pack('<I', len(rows)))
    for key, row in rows:
        primary, extra, status, origin, shared = row
        if status not in STATUS_TO_CODE or origin not in ORIGIN_TO_CODE or shared not in ('', 'shared'):
            raise ValueError('组状态字段异常：' + key)
        for text in (key, primary, extra):
            data = text.encode('utf-8')
            if len(data) > 0xffff:
                raise ValueError('组字符串过长：' + key)
            out += struct.pack('<H', len(data)) + data
        out += bytes((STATUS_TO_CODE[status], ORIGIN_TO_CODE[origin], 1 if shared else 0))
    return bytes(out)


def _read_text(raw, pos):
    if pos + 2 > len(raw):
        raise ValueError('组记录截断')
    size = struct.unpack_from('<H', raw, pos)[0]
    pos += 2
    if pos + size > len(raw):
        raise ValueError('组字符串截断')
    return raw[pos:pos + size].decode('utf-8'), pos + size


def decode_group(raw):
    if len(raw) < 4:
        raise ValueError('组头截断')
    count = struct.unpack_from('<I', raw, 0)[0]
    if not 0 < count <= LIMIT:
        raise ValueError('组行数异常')
    pos, rows, previous = 4, {}, None
    for _ in range(count):
        key, pos = _read_text(raw, pos)
        primary, pos = _read_text(raw, pos)
        extra, pos = _read_text(raw, pos)
        if pos + 3 > len(raw) or not key or key in rows:
            raise ValueError('组记录重复或截断')
        status_code, origin_code, shared = raw[pos:pos + 3]
        pos += 3
        if status_code not in CODE_TO_STATUS or origin_code not in CODE_TO_ORIGIN or shared not in (0, 1):
            raise ValueError('组状态码异常')
        if previous is not None and key.encode('utf-8') <= previous:
            raise ValueError('组键顺序错误')
        previous = key.encode('utf-8')
        status = CODE_TO_STATUS[status_code]
        mapped = status in ('candidate', 'rail')
        if mapped != bool(primary) or (not mapped and extra):
            raise ValueError('组状态与层数据矛盾')
        rows[key] = (primary, extra, status, CODE_TO_ORIGIN[origin_code], 'shared' if shared else '')
    if pos != len(raw):
        raise ValueError('组正文末尾有多余字节')
    return rows


def encode_table_map(blocks):
    ordered = sorted(blocks.items(), key=lambda item: item[0].encode('utf-8'))
    out = bytearray(struct.pack('<I', len(ordered)))
    previous = None
    for key, group_id in ordered:
        data = key.encode('utf-8')
        if not data or len(data) > 0xffff or (previous is not None and data <= previous):
            raise ValueError('方块组名异常或重复')
        previous = data
        out += struct.pack('<H', len(data)) + data + struct.pack('<I', group_id)
    return bytes(out)


def decode_table_map(raw):
    if len(raw) < 4:
        raise ValueError('表清单截断')
    count = struct.unpack_from('<I', raw, 0)[0]
    pos, blocks, previous = 4, {}, None
    for _ in range(count):
        if pos + 2 > len(raw):
            raise ValueError('表清单截断')
        size = struct.unpack_from('<H', raw, pos)[0]
        pos += 2
        if not size or pos + size + 4 > len(raw):
            raise ValueError('表清单项截断')
        key = raw[pos:pos + size]
        pos += size
        if previous is not None and key <= previous:
            raise ValueError('表清单顺序错误或重复')
        previous = key
        group_id = struct.unpack_from('<I', raw, pos)[0]
        pos += 4
        blocks[key.decode('utf-8')] = group_id
    if pos != len(raw):
        raise ValueError('表清单末尾有多余字节')
    return blocks


def _compressed(raw):
    if not 0 < len(raw) <= LIMIT:
        raise ValueError('压缩预算越界')
    return zlib.compress(raw, 6)


def _pack_sections(sections):
    base = HEADER_SIZE + SECTION_SIZE * len(sections)
    body = bytearray(base)
    entries = []
    for section_type, data in sections:
        body += b'\0' * ((-len(body)) % 8)
        offset = len(body)
        body += data
        entries.append(SECTION.pack(section_type, 0, offset, len(data), len(data), zlib.crc32(data), 0))
    header = HEADER.pack(MAGIC, 2, 0, HEADER_SIZE, 0, len(sections), len(body), HEADER_SIZE,
                         SECTION_SIZE * len(sections), 0, 0, 0)
    crc = zlib.crc32(header[:48])
    header = HEADER.pack(MAGIC, 2, 0, HEADER_SIZE, 0, len(sections), len(body), HEADER_SIZE,
                         SECTION_SIZE * len(sections), crc, 0, 0)
    body[:HEADER_SIZE] = header
    body[HEADER_SIZE:base] = b''.join(entries)
    return bytes(body)


def build_container(version, mojang_manifest, group_content, table_infos):
    signatures = sorted(group_content)
    group_ids = {signature: index for index, signature in enumerate(signatures)}
    group_dir, group_data = bytearray(), bytearray()
    for signature in signatures:
        item = group_content[signature]
        compressed = _compressed(item['raw'])
        offset = len(group_data)
        group_data += compressed
        group_dir += GROUP_ENTRY.pack(bytes.fromhex(signature)[:8], offset, len(item['raw']),
                                      len(compressed), zlib.crc32(item['raw']), item['row_count'])
    table_dir, table_maps = bytearray(), bytearray()
    for table_hash in sorted(table_infos):
        info = table_infos[table_hash]
        blocks = {key: group_ids[signature] for key, signature in info['blocks'].items()}
        raw = encode_table_map(blocks)
        compressed = _compressed(raw)
        offset = len(table_maps)
        table_maps += compressed
        table_dir += TABLE_ENTRY.pack(bytes.fromhex(table_hash), offset, len(compressed), len(raw),
                                      zlib.crc32(raw), len(blocks), info['count'], 0)
    target = version.encode('utf-8')
    manifest = {'schema': 2, 'bedrock': version, 'groupCount': len(signatures),
                'tableCount': len(table_infos)}
    manifest_bytes = struct.pack('<4sIIIH', b'MB02', 2, len(signatures), len(table_infos),
                                 len(target)) + target
    container = _pack_sections([(SEC_MANIFEST, manifest_bytes), (SEC_TABLE_DIR, bytes(table_dir)),
                                (SEC_TABLE_MAPS, bytes(table_maps)), (SEC_GROUP_DIR, bytes(group_dir)),
                                (SEC_GROUP_DATA, bytes(group_data))])
    return container, manifest


class Container:
    """解析并校验整个容器，按需解压单个方块组；解析结果在当前对象内缓存。"""

    def __init__(self, payload, target=None):
        self.payload = bytes(payload)
        if len(self.payload) < HEADER_SIZE:
            raise ValueError('容器长度不足')
        values = HEADER.unpack_from(self.payload)
        (magic, major, minor, header_size, flags, count, file_size, table_offset,
         table_size, header_crc, reserved, reserved2) = values
        if magic != MAGIC or major != 2 or minor != 0 or header_size != HEADER_SIZE or flags:
            raise ValueError('容器头不支持')
        if file_size != len(self.payload) or table_offset != HEADER_SIZE or table_size != count * SECTION_SIZE:
            raise ValueError('容器大小或段表位置异常')
        if zlib.crc32(self.payload[:48]) != header_crc:
            raise ValueError('容器头校验失败')
        sections = {}
        for index in range(count):
            item = SECTION.unpack_from(self.payload, table_offset + index * SECTION_SIZE)
            section_type, section_flags, offset, stored, raw, crc, section_reserved = item
            if section_flags or section_reserved or section_type in sections or not 0 < stored <= LIMIT:
                raise ValueError('容器段表异常')
            if offset < table_offset + table_size or offset + stored > len(self.payload):
                raise ValueError('容器段越界')
            data = self.payload[offset:offset + stored]
            if zlib.crc32(data) != crc:
                raise ValueError('容器段校验失败')
            sections[section_type] = (data, raw)
        required = (SEC_MANIFEST, SEC_TABLE_DIR, SEC_TABLE_MAPS, SEC_GROUP_DIR, SEC_GROUP_DATA)
        if any(key not in sections for key in required):
            raise ValueError('容器缺少必要段')
        manifest = sections[SEC_MANIFEST][0]
        if len(manifest) < 18 or manifest[:4] != b'MB02':
            raise ValueError('容器清单格式错误')
        schema, group_count, table_count, target_length = struct.unpack_from('<IIIH', manifest, 4)
        if schema != 2 or len(manifest) != 18 + target_length:
            raise ValueError('容器清单版本或长度错误')
        try:
            bedrock = manifest[18:].decode('utf-8')
        except UnicodeError as exc:
            raise ValueError('容器清单目标无效') from exc
        self.manifest = {'schema': schema, 'bedrock': bedrock, 'groupCount': group_count,
                         'tableCount': table_count}
        if target is not None and bedrock != target:
            raise ValueError('容器目标或格式不匹配')
        self.table_maps = sections[SEC_TABLE_MAPS][0]
        self.group_data = sections[SEC_GROUP_DATA][0]
        self._table_entries = {}
        table_dir = sections[SEC_TABLE_DIR][0]
        if len(table_dir) % TABLE_ENTRY.size:
            raise ValueError('表目录长度异常')
        for index in range(len(table_dir) // TABLE_ENTRY.size):
            entry = TABLE_ENTRY.unpack_from(table_dir, index * TABLE_ENTRY.size)
            digest, offset, stored, raw, crc, blocks, rows, item_reserved = entry
            if item_reserved or offset + stored > len(self.table_maps) or not 0 < stored <= LIMIT:
                raise ValueError('表目录项异常')
            self._table_entries[digest.hex()] = dict(offset=offset, stored=stored, raw=raw, crc=crc,
                                                     blocks=blocks, rows=rows)
        self._group_entries = []
        group_dir = sections[SEC_GROUP_DIR][0]
        if len(group_dir) % GROUP_ENTRY.size:
            raise ValueError('组目录长度异常')
        for index in range(len(group_dir) // GROUP_ENTRY.size):
            entry = GROUP_ENTRY.unpack_from(group_dir, index * GROUP_ENTRY.size)
            digest, offset, raw, stored, crc, rows = entry
            if offset + stored > len(self.group_data) or not 0 < stored <= LIMIT or not 0 < raw <= LIMIT:
                raise ValueError('组目录项异常')
            self._group_entries.append(dict(hash=digest, offset=offset, raw=raw, stored=stored, crc=crc,
                                            rows=rows))
        if self.manifest.get('tableCount') != len(self._table_entries):
            raise ValueError('表数量与容器清单不符')
        if self.manifest.get('groupCount') != len(self._group_entries):
            raise ValueError('组数量与容器清单不符')
        self._group_cache = {}
        self._table_cache = {}

    @staticmethod
    def _inflate(data, expected, crc):
        if not 0 < expected <= LIMIT:
            raise ValueError('解压预算异常')
        inflater = zlib.decompressobj()
        raw = inflater.decompress(data, expected + 1)
        if not inflater.eof or inflater.unused_data or len(raw) != expected or zlib.crc32(raw) != crc:
            raise ValueError('解压或校验失败')
        return raw

    def table_map(self, table_hash):
        entry = self._table_entries.get(table_hash)
        if entry is None:
            raise ValueError('容器缺少表：' + table_hash)
        data = self.table_maps[entry['offset']:entry['offset'] + entry['stored']]
        raw = self._inflate(data, entry['raw'], entry['crc'])
        blocks = decode_table_map(raw)
        if len(blocks) != entry['blocks'] or any(group >= len(self._group_entries) for group in blocks.values()):
            raise ValueError('表清单引用异常')
        return blocks

    def group_rows(self, group_id):
        if group_id in self._group_cache:
            return self._group_cache[group_id]
        if not 0 <= group_id < len(self._group_entries):
            raise ValueError('组 ID 越界')
        entry = self._group_entries[group_id]
        data = self.group_data[entry['offset']:entry['offset'] + entry['stored']]
        raw = self._inflate(data, entry['raw'], entry['crc'])
        rows = decode_group(raw)
        if len(rows) != entry['rows']:
            raise ValueError('组行数与目录不符')
        self._group_cache[group_id] = rows
        return rows

    def table_rows(self, table_hash):
        if table_hash in self._table_cache:
            return self._table_cache[table_hash]
        entry = self._table_entries.get(table_hash)
        if entry is None:
            raise ValueError('容器缺少表：' + table_hash)
        rows = {}
        for group_id in self.table_map(table_hash).values():
            rows.update(self.group_rows(group_id))
        if len(rows) != entry['rows']:
            raise ValueError('表行数与目录不符')
        rows = dict(sorted(rows.items()))
        self._table_cache[table_hash] = rows
        return rows
