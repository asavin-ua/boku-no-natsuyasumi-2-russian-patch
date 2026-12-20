"""Strict packet access to MPEG-2 program streams used by PS2 PSS movies."""
import hashlib
import struct
import bisect
import re
from fractions import Fraction


def packets(data):
    position = 0
    while position < len(data):
        if data[position:position + 3] != b'\0\0\1':
            if not data[position:].strip(b'\0\xff'):
                return
            raise ValueError('PSS packet boundary at ' + hex(position))
        if position + 4 > len(data):
            raise ValueError('Truncated PSS start code')
        stream = data[position + 3]
        if stream == 0xb9:
            end = position + 4
        elif stream == 0xba:
            if position + 14 > len(data):
                raise ValueError('Truncated MPEG-2 pack header')
            if data[position + 4] >> 6 != 1:
                raise ValueError('Expected MPEG-2 pack header')
            end = position + 14 + (data[position + 13] & 7)
        else:
            if position + 6 > len(data):
                raise ValueError('Truncated PSS packet header')
            end = position + 6 + struct.unpack_from('>H', data, position + 4)[0]
        if end <= position or end > len(data):
            raise ValueError('PSS packet exceeds file')
        yield stream, position, end
        position = end


def video_payload(data, start):
    if start + 9 > len(data) or data[start + 6] & 0xc0 != 0x80:
        raise ValueError('Expected MPEG-2 PES header')
    end = start + 6 + struct.unpack_from('>H', data, start + 4)[0]
    payload = start + 9 + data[start + 8]
    if payload > end:
        raise ValueError('PES optional header exceeds packet')
    return payload


def elementary_video(data):
    return b''.join(data[video_payload(data, start):end] for stream, start, end in packets(data) if stream == 0xe0)


def audio_digest(data):
    digest = hashlib.sha256()
    count = 0
    for stream, start, end in packets(data):
        if stream == 0xbd:
            digest.update(data[start:end])
            count += 1
    return count, digest.hexdigest()


def timestamp(data):
    """Read a five-byte MPEG timestamp, retaining the 33-bit clock domain."""
    if len(data) != 5 or any(not data[i] & 1 for i in (0, 2, 4)):
        raise ValueError('Invalid MPEG timestamp marker')
    return ((data[0] & 14) << 29) | (data[1] << 22) | ((data[2] & 254) << 14) | (data[3] << 7) | (data[4] >> 1)


def _timestamp(value, prefix):
    if value < 0 or value >= 1 << 33:
        raise ValueError('MPEG timestamp exceeds clock range')
    return bytes((prefix << 4 | (value >> 29 & 14) | 1, value >> 22 & 255,
                  (value >> 14 & 254) | 1, value >> 7 & 255, (value << 1 & 254) | 1))


def _pack_clock(data, start):
    q = data[start + 4:start + 10]
    base = ((q[0] & 56) << 27) | ((q[0] & 3) << 28) | (q[1] << 20) | ((q[2] & 248) << 12) | ((q[2] & 3) << 13) | (q[3] << 5) | (q[4] >> 3)
    rate = ((data[start + 10] << 14) | (data[start + 11] << 6) | (data[start + 12] >> 2)) * 50
    if not rate:
        raise ValueError('Zero program multiplex rate')
    return base, rate


def _start_codes(video):
    return [(match.start(), video[match.start() + 3]) for match in re.finditer(b'\0\0\1.', video, re.DOTALL)]


def video_info(video):
    """Only MPEG-2 frame pictures with an exact rational frame rate are supported."""
    position = video.find(b'\0\0\1\xb3')
    if position < 0 or position + 12 > len(video):
        raise ValueError('Missing MPEG sequence header')
    width = video[position + 4] << 4 | video[position + 5] >> 4
    height = (video[position + 5] & 15) << 8 | video[position + 6]
    rates = {1: Fraction(24000, 1001), 2: Fraction(24), 3: Fraction(25),
             4: Fraction(30000, 1001), 5: Fraction(30), 6: Fraction(50),
             7: Fraction(60000, 1001), 8: Fraction(60)}
    rate = rates.get(video[position + 7] & 15)
    if rate is None:
        raise ValueError('Unsupported MPEG frame rate')
    vbv = ((video[position + 10] & 31) << 5 | video[position + 11] >> 3) * 2048
    codes = _start_codes(video)
    for offset, kind in codes:
        if kind == 0xb5:
            extension = video[offset + 4:offset + 10]
            identifier = extension[0] >> 4
            if identifier == 1:
                if len(extension) != 6:
                    raise ValueError('Truncated sequence extension')
                bits = format(int.from_bytes(extension, 'big'), '048b')
                width |= int(bits[15:17], 2) << 12
                height |= int(bits[17:19], 2) << 12
                vbv |= int(bits[32:40], 2) * 1024 * 2048
                rate *= Fraction(int(bits[41:43], 2) + 1, int(bits[43:48], 2) + 1)
                break
    for offset, kind in codes:
        if kind == 0xb5 and video[offset + 4] >> 4 == 8:
            if offset + 7 > len(video) or video[offset + 6] & 3 != 3:
                raise ValueError('Field pictures are not supported by the frame scheduler')
    pictures = [offset for offset, kind in codes if kind == 0]
    if not pictures or not vbv:
        raise ValueError('Empty MPEG video or missing VBV buffer')
    return dict(width=width, height=height, fps_num=rate.numerator, fps_den=rate.denominator,
                frame_count=len(pictures), vbv_bytes=vbv)


def compact_video(video):
    """Remove only long zero stuffing immediately before major start codes.

    Three zero bytes are retained before each code, beyond MPEG's byte-alignment
    needs. Slice data and all nonzero bytes remain untouched. The caller must
    compare decoded frame hashes when introducing a new encoder profile.
    """
    boundaries = [offset for offset, kind in _start_codes(video) if kind in (0, 0xb3, 0xb7, 0xb8)]
    output = bytearray()
    cursor = 0
    removed = 0
    for boundary in boundaries:
        end = boundary
        while end > cursor and video[end - 1] == 0:
            end -= 1
        trim = max(0, boundary - end - 3)
        output.extend(video[cursor:boundary - trim])
        removed += trim
        cursor = boundary
    output.extend(video[cursor:])
    if not bytes(output).rstrip(b'\0').endswith(b'\0\0\1\xb7'):
        output.extend(b'\0\0\1\xb7')
    return bytes(output), removed


def _units(video):
    """Decode-order AUs plus display indices, derived from reference/B groups."""
    result = []
    prelude = 0
    for position, kind in _start_codes(video):
        if kind in (0xb3, 0xb8):
            if prelude is None:
                prelude = position
        elif kind == 0:
            if position + 6 > len(video):
                raise ValueError('Truncated picture header')
            picture_type = video[position + 5] >> 3 & 7
            if picture_type not in (1, 2, 3):
                raise ValueError('Unsupported MPEG picture type')
            result.append(dict(start=position if prelude is None else prelude,
                               picture=position, kind=picture_type))
            prelude = None
    if not result or result[0]['kind'] != 1:
        raise ValueError('Replacement must start with an I picture')
    display = 0
    i = 0
    while i < len(result):
        if result[i]['kind'] not in (1, 2):
            raise ValueError('Invalid reference-picture order')
        end = i + 1
        while end < len(result) and result[end]['kind'] == 3:
            end += 1
        if i == 0 and end != 1:
            raise ValueError('Open-GOP leading B pictures are not supported at clip start')
        result[i]['display'] = display + end - i - 1
        for j in range(i + 1, end):
            result[j]['display'] = display + j - i - 1
        display += end - i
        i = end
    for i, unit in enumerate(result):
        unit['end'] = result[i + 1]['start'] if i + 1 < len(result) else len(video)
    return result


def _video_header(source, start, payload_size, first, extra_stuffing=0):
    payload_start = video_payload(source, start)
    header = bytearray(source[start:payload_start])
    available = source[start + 8]
    extension = 3 if source[start + 7] & 1 else 0
    if source[start + 7] & 0x3e:
        raise ValueError('Unsupported optional video PES fields')
    if available < 10 + extension:
        raise ValueError('Template video PES needs ten reserved timestamp bytes')
    optional = source[payload_start - extension:payload_start] if extension else b''
    header[7] &= 0x3f
    header[9:] = b'\xff' * available
    used = 0
    if first is not None:
        pts, dts = first
        if pts != dts:
            header[7] |= 0xc0
            header[9:19] = _timestamp(pts, 3) + _timestamp(dts, 1)
            used = 10
        else:
            header[7] |= 0x80
            header[9:14] = _timestamp(pts, 2)
            used = 5
    header[9 + used:9 + used + extension] = optional
    if extra_stuffing:
        if available + extra_stuffing > 255:
            raise ValueError('PES header stuffing exceeds limit')
        header.extend(b'\xff' * extra_stuffing)
        header[8] += extra_stuffing
    struct.pack_into('>H', header, 4, len(header) - 6 + payload_size)
    return header


def _padding(size):
    if size < 6 or size > 65541:
        raise ValueError('Invalid padding packet size')
    return b'\0\0\1\xbe' + struct.pack('>H', size - 6) + b'\xff' * (size - 6)


def _template_clock_skew(template, video, decode_base, period):
    """Bound the working template's SCR/byte-rate model versus picture DTS.

    PS2STR's pack clock can put the end of a frame after its nominal DTS.
    Preserve that measured bound rather than assuming a DVD-style zero skew.
    """
    spans = []
    sent = 0
    scr = rate = pack_start = None
    for stream, start, end in packets(template):
        if stream == 0xba:
            scr, rate = _pack_clock(template, start)
            pack_start = start
        elif stream == 0xe0:
            payload = video_payload(template, start)
            spans.append((sent, scr + (payload - pack_start - 10) * 90000 / rate, rate))
            sent += end - payload
    offsets = [span[0] for span in spans]
    latest = 0
    for i, unit in enumerate(_units(video)):
        end = unit['end']
        while end > unit['picture'] and video[end - 1] == 0:
            end -= 1
        end = min(unit['end'], end + 3)
        index = bisect.bisect_right(offsets, end - 1) - 1
        offset, arrival, rate = spans[index]
        latest = max(latest, arrival + (end - offset) * 90000 / rate - decode_base - i * period)
    return latest


def replace_video(template, elementary):
    """Schedule new MPEG pictures in the original PSS's video slots.

    Pack/SCR records, every audio packet and its physical offset are retained.
    Legal inter-picture stuffing is replaced by program-stream padding, allowing
    variable picture sizes without tying new frames to old byte offsets. AUs are
    sent in decode order, within the sequence VBV bound and the known-working
    template's measured SCR-to-DTS delivery skew.
    Video PES timestamps describe the first picture starting in each PES.
    """
    original_video = elementary_video(template)
    before, after = video_info(original_video), video_info(elementary)
    for key in ('width', 'height', 'fps_num', 'fps_den', 'frame_count'):
        if before[key] != after[key]:
            raise ValueError('Replacement video differs in ' + key)
    period = Fraction(90000 * after['fps_den'], after['fps_num'])
    if period.denominator != 1:
        raise ValueError('Frame period must be an integral number of 90 kHz ticks')
    period = int(period)
    video, removed = compact_video(elementary)
    units = _units(video)
    old_packets = list(packets(template))
    first_packet = next(start for stream, start, end in old_packets if stream == 0xe0)
    if template[first_packet + 7] & 0xc0 != 0xc0:
        raise ValueError('Template first picture must have PTS and DTS')
    pts_base = timestamp(template[first_packet + 9:first_packet + 14])
    dts_base = timestamp(template[first_packet + 14:first_packet + 19])
    clock_skew = _template_clock_skew(template, original_video, dts_base, period)
    decode_times = [dts_base + i * period for i in range(len(units))]
    ends = [unit['end'] for unit in units]
    picture_positions = [unit['picture'] for unit in units]
    buffer_size = min(before['vbv_bytes'], after['vbv_bytes'])
    if max(unit['end'] - unit['start'] for unit in units) > buffer_size:
        raise ValueError('A picture exceeds the VBV buffer')
    output = bytearray()
    sent = 0
    completed = 0
    worst_margin = float('inf')
    peak_buffer = 0
    scr, rate, pack_start = None, None, None
    video_packets = padding_packets = 0
    for stream, start, end in old_packets:
        if stream == 0xba:
            scr, rate = _pack_clock(template, start)
            pack_start = start
        if stream != 0xe0:
            output.extend(template[start:end])
            continue
        if scr is None:
            raise ValueError('Video PES precedes first pack clock')
        payload_start = video_payload(template, start)
        capacity = end - payload_start
        arrival_start = scr + (payload_start - pack_start - 10) * 90000 / rate
        consumed_count = bisect.bisect_right(decode_times, arrival_start)
        consumed = ends[consumed_count - 1] if consumed_count else 0
        allowed = max(0, consumed + buffer_size - sent)
        size = min(capacity, len(video) - sent, allowed)
        if size:
            index = bisect.bisect_left(picture_positions, sent)
            first = None
            if index < len(units) and picture_positions[index] < sent + size:
                first = (pts_base + units[index]['display'] * period, decode_times[index])
            leftover = capacity - size
            stuffing = leftover if leftover < 6 else 0
            header = _video_header(template, start, size, first, stuffing)
            output.extend(header)
            output.extend(video[sent:sent + size])
            while completed < len(units) and ends[completed] <= sent + size:
                arrival = arrival_start + (ends[completed] - sent + stuffing) * 90000 / rate
                margin = decode_times[completed] - arrival
                if margin < -clock_skew:
                    raise ValueError('Video underflow at frame %d: %.3f ms late' % (completed, -margin / 90))
                worst_margin = min(worst_margin, margin)
                completed += 1
            sent += size
            peak_buffer = max(peak_buffer, sent - consumed)
            if leftover >= 6:
                output.extend(_padding(leftover))
                padding_packets += 1
            video_packets += 1
        else:
            output.extend(_padding(end - start))
            padding_packets += 1
        if len(output) != end:
            raise ValueError('PSS slot size changed')
    if sent != len(video) or completed != len(units):
        raise ValueError('Template has insufficient video slots')
    # Preserve a permitted zero/FF file tail if the parser stopped there.
    last_end = old_packets[-1][2]
    output.extend(template[last_end:])
    result = bytes(output)
    if len(result) != len(template) or elementary_video(result) != video:
        raise ValueError('PSS video read-back differs from scheduled stream')
    if audio_digest(result) != audio_digest(template):
        raise ValueError('Japanese audio packets changed')
    preserved = [(stream, start, end) for stream, start, end in old_packets if stream not in (0xe0, 0xbe)]
    for stream, start, end in preserved:
        if result[start:end] != template[start:end]:
            raise ValueError('Non-video packet or its physical offset changed')
    report = dict(video=after, original_audio_packets=audio_digest(template)[0],
                  original_audio_sha256=audio_digest(template)[1],
                  compacted_video_sha256=hashlib.sha256(video).hexdigest(),
                  zero_stuffing_removed=removed, video_packets=video_packets,
                  padding_packets=padding_packets, preserved_packet_offsets=len(preserved),
                  pts_base=pts_base, dts_base=dts_base, frame_period_ticks=period,
                  vbv_buffer_bytes=buffer_size, peak_buffer_bytes=peak_buffer,
                  template_clock_skew_ms=round(clock_skew / 90, 3),
                  minimum_decode_margin_ms=round(worst_margin / 90, 3))
    return result, report
