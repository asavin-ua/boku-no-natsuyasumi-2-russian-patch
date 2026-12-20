"""Translate ferry/ending PSS subtitles, cache results, preserve exact Japanese audio.

Public integration: compile_remaining_video(read_japanese, manifest) returns
an ISO-path -> bytes dictionary and one verification report per movie.
"""
from baseline import credit_video
from project_paths import font_path
from pathlib import Path
import argparse
import collections
import hashlib
import json
import re
import tempfile

from intro_video import (run_ffmpeg, ffmpeg, ass_time, decoded_frame_hashes, subtitle_margin,
                         ENCODING_ARGS, publish_cache)
from pss import elementary_video, audio_digest, replace_video, video_info

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'sources/video/remaining.json'
CACHE = ROOT / 'work/cache/video'
PROFILES = {'movie/m06.pss': (320, 240, 150), 'movie/m21.pss': (320, 240, 150),
            'movie/m15.pss': (640, 480, 9139), 'movie/m22.pss': (640, 480, 9139)}


def encoding_args(movie):
    args = list(ENCODING_ARGS)
    # The endings' original packet schedule has less early decode headroom
    # than M14. Keep the strict mux/VBV checks and reduce the encoded rate.
    if movie['height'] == 480:
        for option in ['-b:v', '-minrate', '-maxrate']:
            args[args.index(option) + 1] = '3000000'
        # Limit the initial burst: the default occupancy makes M15 frame 9
        # miss its decode deadline with the raised ferry announcement.
        args += ['-rc_init_occupancy', '1100000']
    return args


def load_source():
    source = json.loads(SOURCE.read_text(encoding='utf-8'))
    if source['format'] != 1 or source['restore_japanese'] != ['movie/m02.pss']:
        raise ValueError('Unexpected remaining-video source profile')
    if {m['movie'] for m in source['movies']} != PROFILES.keys() or len(source['movies']) != 4:
        raise ValueError('Remaining-video movie set differs')
    for movie in source['movies']:
        if (movie['width'], movie['height'], movie['frame_count']) != PROFILES[movie['movie']] or movie['fps'] != 30:
            raise ValueError('Unexpected remaining-video frame profile')
        if not 8 <= movie['font_size'] <= 28 or not 0 <= movie['margin'] < movie['width'] // 4:
            raise ValueError('Invalid remaining-video subtitle style')
        cursor = 0
        for segment in movie['segments']:
            if segment['source'] not in {'japanese', 'english'} or segment['start_frame'] != cursor:
                raise ValueError('Discontinuous remaining-video segments')
            cursor = segment['end_frame']
            if not segment['start_frame'] < cursor <= movie['frame_count']:
                raise ValueError('Out-of-range remaining-video segment')
        if cursor != movie['frame_count']:
            raise ValueError('Remaining-video segments changed frame count')
        cues = [cue for key in movie['cue_sets'] for cue in source['cue_sets'][key]]
        seen, previous = set(), 0
        for cue in cues:
            start, end = cue['start_frame'], cue['end_frame']
            if not isinstance(start, int) or not isinstance(end, int) or not previous <= start < end <= movie['frame_count']:
                raise ValueError('Overlapping/out-of-range remaining subtitle')
            if cue['id'] in seen or not cue['text'].strip() or any(c in cue['text'] for c in '{}\\'):
                raise ValueError('Invalid remaining subtitle text/ID')
            if cue['kind'] not in {'dialogue', 'narration', 'announcement'}:
                raise ValueError('Credits/title translation is not permitted')
            if not any(s['source'] == 'japanese' and s['start_frame'] <= start < end <= s['end_frame']
                       for s in movie['segments']):
                raise ValueError('Subtitle must overlay clean Japanese plot video')
            seen.add(cue['id'])
            previous = end
        movie['cues'] = cues
    return source


def ass_document(movie):
    small = movie['height'] == 240
    outline, shadow = (1, 0) if small else (2, 1)
    vertical = subtitle_margin(movie['height'])
    margin = movie['margin']
    lines = ['[Script Info]', 'ScriptType: v4.00+', f"PlayResX: {movie['width']}",
             f"PlayResY: {movie['height']}", 'WrapStyle: 0', 'ScaledBorderAndShadow: yes',
             '', '[V4+ Styles]',
             'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
             f"Style: Dialogue,Arial,{movie['font_size']},&H00FFFFFF,&H00FFFFFF,&H00181818,&H60000000,0,0,0,0,100,100,0,0,1,{outline},{shadow},2,{margin},{margin},{vertical},1",
             '', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    for cue in movie['cues']:
        text = cue['text'].replace('\n', '\\N')
        lines.append(f"Dialogue: 0,{ass_time(cue['start_frame'], 30)},{ass_time(cue['end_frame'], 30)},Dialogue,,0,0,0,,{text}")
    return '\n'.join(lines) + '\n'


def filter_graph(movie, ass):
    segments = movie['segments']
    counts = collections.Counter(s['source'] for s in segments)
    labels = {}
    filters = []
    for source, count in counts.items():
        index = 0 if source == 'japanese' else 1
        if count > 1:
            labels[source] = [f'{source}{i}' for i in range(count)]
            filters.append(f'[{index}:v]split={count}' + ''.join(f'[{label}]' for label in labels[source]))
        else:
            labels[source] = [f'{index}:v']
    cursors = collections.Counter()
    for i, segment in enumerate(segments):
        source = segment['source']
        label = labels[source][cursors[source]]
        cursors[source] += 1
        offset = movie['credit_first_frame'] if source == 'english' else 0
        start, end = segment['start_frame'] - offset, segment['end_frame'] - offset
        if start < 0:
            raise ValueError('English credit sequence starts too late')
        filters.append(f"[{label}]trim=start_frame={start}:end_frame={end},settb=1/30,setpts=N[part{i}]")
    inputs = ''.join(f'[part{i}]' for i in range(len(segments)))
    filters.append(inputs + f'concat=n={len(segments)}:v=1:a=0,ass={ass}[ru]')
    return ';'.join(filters)


def runtime_fingerprint():
    import pss
    digest = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return dict(ffmpeg=digest(ffmpeg()), font=digest(font_path('arial.ttf')),
                mux=digest(pss.__file__), render=digest(__file__))


def render_inputs(japanese, english, movie, runtime):
    return dict(format=1, japanese_sha256=hashlib.sha256(japanese).hexdigest(),
                english_sha256=hashlib.sha256(english).hexdigest(),
                profile={k: movie[k] for k in ['movie', 'width', 'height', 'fps', 'frame_count']},
                credit_first_frame=movie.get('credit_first_frame'), segments=movie['segments'], ass_sha256=hashlib.sha256(ass_document(movie).encode('utf-8-sig')).hexdigest(),
                encoding_args=encoding_args(movie), runtime=runtime)


def read_cache(folder, key, inputs, japanese, movie):
    try:
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        path = folder / 'movie.pss'
        if manifest['format'] != 1 or manifest['key'] != key or manifest['inputs'] != inputs or path.stat().st_size != manifest['bytes']:
            return None
        data = path.read_bytes()
        report = manifest['report']
        if (hashlib.sha256(data).hexdigest() != manifest['sha256']
                or report['output_sha256'] != manifest['sha256']
                or report['decoded_frames_verified'] != movie['frame_count']
                or audio_digest(data) != audio_digest(japanese)
                or tuple(report['original_audio']) != audio_digest(japanese)):
            return None
        return data, dict(report, cache_hit=True, cache_key=key)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_cache(folder, key, inputs, data, report):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = dict(format=1, key=key, inputs=inputs, bytes=len(data),
                    sha256=hashlib.sha256(data).hexdigest(), report=report)
    with tempfile.TemporaryDirectory(prefix='.publish-', dir=folder) as name:
        temporary = Path(name)
        (temporary / 'movie.pss').write_bytes(data)
        (temporary / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (temporary / 'movie.pss').replace(folder / 'movie.pss')
        (temporary / 'manifest.json').replace(folder / 'manifest.json')


def save_previews(video, movie, folder):
    from PIL import Image, ImageDraw, ImageFont
    output = ROOT / 'reports/remaining/video/ru'
    output.mkdir(parents=True, exist_ok=True)
    frames = [(cue['id'], (cue['start_frame'] + cue['end_frame']) // 2) for cue in movie['cues']]
    if movie['frame_count'] > 1000:
        frames += [('english-credits', 3900), ('ending-shot', 9000), ('english-publisher', 9060)]
    expression = '+'.join(f'eq(n,{frame})' for _, frame in frames)
    run_ffmpeg(['-y', '-i', str(video), '-vf', f"select='{expression}'", '-fps_mode', 'vfr',
                str(folder / 'preview-%03d.png')], ROOT)
    # FFmpeg emits in frame order, including the late closing announcement.
    frames = sorted(frames, key=lambda pair: pair[1])
    sheet = Image.new('RGB', (1280, ((len(frames) + 3) // 4) * 260), '#202830')
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(font_path('arial.ttf'), 14)
    stem = Path(movie['movie']).stem
    for i, (label, frame) in enumerate(frames):
        with Image.open(folder / f'preview-{i+1:03d}.png') as picture:
            picture.convert('RGB').save(output / f'{stem}-{label}.png')
            thumb = picture.convert('RGB').resize((320, 240), Image.Resampling.LANCZOS)
        x,y = i % 4 * 320, i // 4 * 260
        draw.text((x+4, y+1), f'{stem} {label} {frame}/30', font=font, fill='white')
        sheet.paste(thumb, (x, y+20))
    sheet.save(output / f'{stem}-contact.jpg', quality=95)


def render_movie(japanese, english, movie):
    work = ROOT / 'work'
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='remaining-video-', dir=work) as directory:
        folder = Path(directory)
        original = folder / 'japanese.m2v'
        reference = folder / 'english.m2v'
        encoded = folder / 'russian.m2v'
        ass = folder / 'russian.ass'
        original.write_bytes(elementary_video(japanese))
        inputs = ['-i', str(original)]
        if english:
            reference.write_bytes(english)
            inputs += ['-i', str(reference)]
        for path in ([original, reference] if english else [original]):
            profile = video_info(path.read_bytes())
            if (profile['width'], profile['height'], profile['fps_num'], profile['fps_den']) != (movie['width'], movie['height'], 30, 1):
                raise ValueError('Input movie differs from expected frame profile')
            if path == original and profile['frame_count'] != movie['frame_count']:
                raise ValueError('Unexpected Japanese movie frame count')
        ass.write_text(ass_document(movie), encoding='utf-8-sig')
        run_ffmpeg(['-n', *inputs, '-filter_complex',
                    filter_graph(movie, ass.relative_to(ROOT).as_posix()), '-map', '[ru]', '-an',
                    *encoding_args(movie), str(encoded)], ROOT)
        output, mux_report = replace_video(japanese, encoded.read_bytes())
        remuxed = folder / 'remuxed.m2v'
        remuxed.write_bytes(elementary_video(output))
        frames, actual = decoded_frame_hashes(encoded), decoded_frame_hashes(remuxed)
        if len(frames) != movie['frame_count'] or frames != actual:
            raise ValueError('PSS replacement changed decoded frames')
        if audio_digest(output) != audio_digest(japanese):
            raise ValueError('Remaining movie audio differs from Japanese packets')
        save_previews(remuxed, movie, folder)
    report = dict(movie=movie['movie'], translated_cues=len(movie['cues']),
                  frames=movie['frame_count'], fps=30, width=movie['width'], height=movie['height'],
                  decoded_frames_verified=len(frames), original_audio=list(audio_digest(japanese)),
                  original_audio_preserved=True, source_sha256=hashlib.sha256(japanese).hexdigest(),
                  english_reference_sha256=hashlib.sha256(english).hexdigest(),
                  output_sha256=hashlib.sha256(output).hexdigest(), output_bytes=len(output),
                  preserved_english_segments=[s for s in movie['segments'] if s['source'] == 'english'],
                  mux=mux_report, emulator_tested=False)
    return output, report


def compile_remaining_video(read_japanese, manifest):
    source = load_source()
    replacements, reports = {}, []
    for path in source['restore_japanese']:
        data = read_japanese(path)
        replacements[path] = data
        reports.append(dict(movie=path, translated_cues=0, restored_japanese=True,
                            reason='Fireworks only; no text', original_audio_preserved=True,
                            original_audio=list(audio_digest(data)), output_sha256=hashlib.sha256(data).hexdigest(),
                            output_bytes=len(data), cache_hit=False, emulator_tested=False))
    runtime = runtime_fingerprint()
    for movie in source['movies']:
        name = movie['movie']
        japanese, english = read_japanese(name), b''
        if any(s['source'] == 'english' for s in movie['segments']):
            english = credit_video(name, manifest)
            movie['credit_first_frame'] = manifest['credits'][name]['first_frame']
        inputs = render_inputs(japanese, english, movie, runtime)
        key = hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        folder = CACHE / Path(movie['movie']).stem
        cached = read_cache(folder, key, inputs, japanese, movie)
        if cached is None:
            data, report = render_movie(japanese, english, movie)
            saved = publish_cache(write_cache, folder, 'movie.pss', key, inputs, data, report)
            report = dict(report, cache_hit=False, cache_key=key, cache_written=saved)
        else:
            data, report = cached
        replacements[movie['movie']] = data
        reports.append(report)
    destination = ROOT / 'reports/remaining/video'
    destination.mkdir(parents=True, exist_ok=True)
    (destination / 'compiled.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return replacements, reports


if __name__ == '__main__':
    from disc import Disc
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--japanese', type=Path, required=True)
    from baseline import audit_resources
    args = parser.parse_args()
    original = Disc(args.japanese)
    try:
        _, reports = compile_remaining_video(original.read, audit_resources())
        print(json.dumps([{k:r[k] for k in ['movie', 'translated_cues', 'output_sha256', 'cache_hit']}
                          for r in reports]))
    finally:
        original.file.close()
