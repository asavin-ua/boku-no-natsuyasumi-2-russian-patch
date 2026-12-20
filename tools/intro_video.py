"""Render the opening's Russian text on Japanese video and preserve its PSS audio."""
from project_paths import font_path
from pathlib import Path
import hashlib
import inspect
import json
import re
import subprocess
import tempfile
import warnings

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'sources/video/m14.json'
CACHE_FORMAT = 1
ENCODING_ARGS = ['-c:v', 'mpeg2video', '-pix_fmt', 'yuv420p', '-r', '30', '-fps_mode', 'cfr',
                 '-b:v', '4500000', '-minrate', '4500000', '-maxrate', '4500000',
                 '-bufsize', '1835008', '-g', '15', '-bf', '2',
                 '-flags', '+ildct+ilme', '-top', '1', '-f', 'mpeg2video']


def load_subtitles():
    source = json.loads(SOURCE.read_text(encoding='utf-8'))
    if (source['format'], source['width'], source['height'], source['fps'], source['frame_count']) != (1, 640, 480, 30, 7314):
        raise ValueError('Unexpected opening movie profile')
    if source['credits_start_frame'] != 4200:
        raise ValueError('Unexpected English credits cut frame')
    date = source['date_card']
    frame_keys = ('start_frame', 'end_frame', 'erase_start_frame', 'erase_end_frame',
                  'fade_in_frames', 'fade_out_frames')
    if not all(isinstance(date[key], int) for key in frame_keys):
        raise ValueError('Date card times must be integer frame numbers')
    if not 0 <= date['erase_start_frame'] <= date['start_frame'] < date['end_frame'] <= date['erase_end_frame'] <= 151:
        raise ValueError('Date replacement must stay within the original black shot')
    if (min(date['fade_in_frames'], date['fade_out_frames']) < 0
            or date['fade_in_frames'] + date['fade_out_frames'] > date['end_frame'] - date['start_frame']):
        raise ValueError('Invalid date card fades')
    if not date['text'].strip() or any(c in date['text'] for c in '{}\\'):
        raise ValueError('Empty date card or ASS control characters')
    if (len(date['position']) != 2 or not 0 <= date['position'][0] < source['width']
            or not 0 <= date['position'][1] < source['height'] or not 8 <= date['font_size'] <= 64):
        raise ValueError('Invalid date card placement')
    ids = set()
    previous_end = 0
    for cue in source['cues']:
        if not re.fullmatch(r'm14-\d{3}', cue['id']) or cue['id'] in ids:
            raise ValueError('Invalid or duplicate opening subtitle ID')
        if not all(isinstance(cue[key], int) for key in ('start_frame', 'end_frame')):
            raise ValueError('Subtitle times must be integer frame numbers')
        if not previous_end <= cue['start_frame'] < cue['end_frame'] <= source['credits_start_frame']:
            raise ValueError('Duplicate or out-of-range subtitle: ' + cue['id'])
        if not cue['text'].strip() or any(c in cue['text'] for c in '{}\\'):
            raise ValueError('Empty subtitle or ASS control characters: ' + cue['id'])
        if cue['kind'] not in ('dialogue', 'narration'):
            raise ValueError('Title and staff credits must remain English')
        ids.add(cue['id'])
        previous_end = cue['end_frame']
    return source


def ass_time(frame, fps):
    # Flooring to centiseconds keeps the intended start/end on a 30 fps grid.
    centiseconds = frame * 100 // fps
    return f'{centiseconds // 360000}:{centiseconds // 6000 % 60:02}:{centiseconds // 100 % 60:02}.{centiseconds % 100:02}'


def subtitle_margin(height):
    # Keep the bottom line clear of CRT overscan at both PS2 movie sizes.
    return {480: 56, 240: 28}[height]


def ass_document(source):
    lines = ['[Script Info]', 'ScriptType: v4.00+', 'PlayResX: 640', 'PlayResY: 480',
             'WrapStyle: 0', 'ScaledBorderAndShadow: yes', '', '[V4+ Styles]',
             'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
             f"Style: Dialogue,Arial,22,&H00FFFFFF,&H00FFFFFF,&H00181818,&H60000000,0,0,0,0,100,100,0,0,1,2,1,2,32,32,{subtitle_margin(source['height'])},1",
             'Style: Date,Arial,24,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1',
             '', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    date = source['date_card']
    x, y = date['position']
    fade_in = date['fade_in_frames'] * 1000 // source['fps']
    fade_out = date['fade_out_frames'] * 1000 // source['fps']
    override = f"{{\\pos({x},{y})\\fs{date['font_size']}\\fad({fade_in},{fade_out})}}"
    lines.append(f"Dialogue: 0,{ass_time(date['start_frame'], source['fps'])},{ass_time(date['end_frame'], source['fps'])},Date,,0,0,0,,{override}{date['text']}")
    for cue in source['cues']:
        text = cue['text'].replace('\n', '\\N')
        lines.append(f"Dialogue: 0,{ass_time(cue['start_frame'], source['fps'])},{ass_time(cue['end_frame'], source['fps'])},Dialogue,,0,0,0,,{text}")
    return '\n'.join(lines) + '\n'


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run_ffmpeg(args, cwd):
    result = subprocess.run([ffmpeg(), '-hide_banner', '-nostdin', '-loglevel', 'warning', *args],
                            cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('FFmpeg failed: ' + result.stderr.decode(errors='replace')[-4000:])
    return result


def filter_graph(source, ass_path):
    cut = source['credits_start_frame']
    relative_cut = cut - source['credit_first_frame']
    if relative_cut < 0:
        raise ValueError('Opening credits start too late')
    date = source['date_card']
    ass = ass_path.relative_to(ROOT).as_posix()
    return (f'[0:v]trim=end_frame={cut},settb=1/30,setpts=N,'
            f"drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='gte(n,{date['erase_start_frame']})*lt(n,{date['erase_end_frame']})'[ja];"
            f'[1:v]trim=start_frame={relative_cut},settb=1/30,setpts=N[en];'
            f'[ja][en]concat=n=2:v=1:a=0,ass={ass}[ru]')


def decoded_frame_hashes(path):
    result = run_ffmpeg(['-xerror', '-err_detect', 'explode', '-i', str(path),
                         '-an', '-fps_mode', 'passthrough', '-f', 'framemd5', '-'], ROOT)
    frames = [line for line in result.stdout.splitlines() if line and not line.startswith(b'#')]
    return frames


def save_previews(video, source, folder):
    from PIL import Image, ImageDraw, ImageFont
    destination = ROOT / 'reports/intro-m14'
    destination.mkdir(parents=True, exist_ok=True)
    date = source['date_card']
    frames = [('date-card', (date['start_frame'] + date['end_frame']) // 2)]
    frames.extend((cue['id'], (cue['start_frame'] + cue['end_frame']) // 2) for cue in source['cues'])
    frames.extend([('english-title', 4740), ('english-credits', 5080), ('english-credits-late', 5940)])
    expected = {name + '.png' for name, _ in frames}
    for obsolete in destination.glob('m14-*.png'):
        if re.fullmatch(r'm14-\d{3}\.png', obsolete.name) and obsolete.name not in expected:
            obsolete.unlink()
    expression = '+'.join(f'eq(n,{frame})' for _, frame in frames)
    run_ffmpeg(['-i', str(video), '-vf', "select='" + expression + "'", '-fps_mode', 'vfr',
                '-frames:v', str(len(frames)), str(folder / 'preview-%02d.png')], ROOT)
    sheet = Image.new('RGB', (640, ((len(frames) + 1) // 2) * 258), (32, 40, 48))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(font_path('arial.ttf'), 13)
    for index, (name, frame) in enumerate(frames):
        with Image.open(folder / f'preview-{index + 1:02d}.png') as image:
            image.convert('RGB').save(destination / (name + '.png'))
            thumb = image.convert('RGB').resize((320, 240), Image.Resampling.LANCZOS)
        x, y = index % 2 * 320, index // 2 * 258
        draw.text((x + 4, y + 2), f'{name}  {frame / source["fps"]:.2f}s', font=font, fill='white')
        sheet.paste(thumb, (x, y + 18))
    sheet.save(destination / 'contact-sheet.jpg', quality=90)


def _render_intro(japanese_pss, english_m2v, source):
    from pss import elementary_video, replace_video, audio_digest
    before_audio = audio_digest(japanese_pss)
    work = ROOT / 'work'
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='intro-', dir=work) as folder:
        folder = Path(folder)
        original, english = folder / 'original.m2v', folder / 'english.m2v'
        encoded, subtitles = folder / 'russian.m2v', folder / 'russian.ass'
        original.write_bytes(elementary_video(japanese_pss))
        english.write_bytes(english_m2v)
        subtitles.write_text(ass_document(source), encoding='utf-8-sig')
        run_ffmpeg(['-n', '-i', str(original), '-i', str(english),
                    '-filter_complex', filter_graph(source, subtitles), '-map', '[ru]', '-an',
                    *ENCODING_ARGS, str(encoded)], ROOT)
        output, mux_report = replace_video(japanese_pss, encoded.read_bytes())
        remuxed = folder / 'remuxed.m2v'
        remuxed.write_bytes(elementary_video(output))
        encoded_frames, remuxed_frames = decoded_frame_hashes(encoded), decoded_frame_hashes(remuxed)
        if len(encoded_frames) != source['frame_count'] or encoded_frames != remuxed_frames:
            raise ValueError('PSS remux changed decoded opening frames')
        save_previews(remuxed, source, folder)
    if audio_digest(output) != before_audio:
        raise ValueError('Opening audio packets changed')
    report = dict(movie=source['movie'], frames=source['frame_count'], fps=source['fps'],
                  subtitle_cues=len(source['cues']), english_credits_from_frame=source['credits_start_frame'],
                  decoded_frames_verified=len(encoded_frames),
                  date_card=source['date_card'],
                  source_sha256=hashlib.sha256(japanese_pss).hexdigest(),
                  english_reference_sha256=hashlib.sha256(english_m2v).hexdigest(),
                  output_sha256=hashlib.sha256(output).hexdigest(), audio_packets=before_audio[0],
                  original_audio_sha256=before_audio[1], original_audio_preserved=True,
                  mux=mux_report, emulator_tested=False)
    return output, report


def _file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def runtime_fingerprint():
    import pss
    return dict(ffmpeg_sha256=_file_hash(ffmpeg()),
                arial_sha256=_file_hash(font_path('arial.ttf')),
                mux_sha256=_file_hash(pss.__file__),
                render_sha256=hashlib.sha256(inspect.getsource(_render_intro).encode('utf-8')).hexdigest())


def cache_key(japanese_pss, english_m2v, source):
    inputs = dict(format=CACHE_FORMAT,
                  japanese_sha256=hashlib.sha256(japanese_pss).hexdigest(),
                  english_sha256=hashlib.sha256(english_m2v).hexdigest(),
                  ass_sha256=hashlib.sha256(ass_document(source).encode('utf-8-sig')).hexdigest(),
                  profile={key: source[key] for key in ('width', 'height', 'fps', 'frame_count', 'credits_start_frame')},
                  filter_graph=filter_graph(source, ROOT / 'subtitles.ass'),
                  encoding_args=ENCODING_ARGS, runtime=runtime_fingerprint())
    encoded = json.dumps(inputs, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest(), inputs


def _read_cache(folder, key, inputs, source, japanese_pss):
    from pss import audio_digest
    try:
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        movie = folder / 'm14.pss'
        if (manifest['format'] != CACHE_FORMAT or manifest['key'] != key or manifest['inputs'] != inputs
                or movie.stat().st_size != manifest['bytes']):
            return None
        data = movie.read_bytes()
        report = manifest['report']
        actual_hash = hashlib.sha256(data).hexdigest()
        original_audio = audio_digest(japanese_pss)
        if (actual_hash != manifest['sha256'] or report['output_sha256'] != actual_hash
                or report['source_sha256'] != inputs['japanese_sha256']
                or report['english_reference_sha256'] != inputs['english_sha256']
                or report['decoded_frames_verified'] != source['frame_count']
                or not report['original_audio_preserved']
                or (report['audio_packets'], report['original_audio_sha256']) != original_audio
                or audio_digest(data) != original_audio):
            return None
        return data, report
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_cache(folder, key, inputs, data, report):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = dict(format=CACHE_FORMAT, key=key, inputs=inputs, bytes=len(data),
                    sha256=hashlib.sha256(data).hexdigest(), report=report)
    # Replace the data atomically, then publish its manifest. Interrupted pairs miss safely.
    with tempfile.TemporaryDirectory(prefix='.intro-cache-', dir=folder.parent) as temporary:
        temporary = Path(temporary)
        movie, metadata = temporary / 'm14.pss', temporary / 'manifest.json'
        movie.write_bytes(data)
        metadata.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        movie.replace(folder / 'm14.pss')
        metadata.replace(folder / 'manifest.json')


def publish_cache(writer, folder, filename, key, inputs, data, report):
    """A checked render is usable even if this user cannot update the cache."""
    try:
        # Never replace an existing pair we were unable to inspect.
        for name in ('manifest.json', filename):
            try:
                with (folder / name).open('rb'):
                    pass
            except FileNotFoundError:
                continue
        writer(folder, key, inputs, data, report)
    except PermissionError:
        warnings.warn(f"Cache access denied for {report['movie']}. Using verified render.", RuntimeWarning)
        return False
    return True


def compile_intro(japanese_pss, english_m2v, first_frame):
    source = dict(load_subtitles(), credit_first_frame=first_frame)
    key, inputs = cache_key(japanese_pss, english_m2v, source)
    folder = ROOT / 'work/cache/intro'
    cached = _read_cache(folder, key, inputs, source, japanese_pss)
    if cached is not None:
        data, report = cached
        return data, dict(report, cache_hit=True, cache_key=key)
    data, report = _render_intro(japanese_pss, english_m2v, source)
    saved = publish_cache(_write_cache, folder, 'm14.pss', key, inputs, data, report)
    return data, dict(report, cache_hit=False, cache_key=key, cache_written=saved)
