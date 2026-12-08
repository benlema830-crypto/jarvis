"""Put the room camera into OBS: a Media Source on the camera's own live feed, in its own scene.

    python scripts/obs_room_camera.py            # show what would change
    python scripts/obs_room_camera.py --apply    # back the scene collection up, then write it

The feed fills the canvas, centred. Until 2026-12-05 the camera lay on its side and the item was turned 90 degrees;
it stands upright on the dresser now (2026-12-08), so the item is not turned, and running this again puts an
item still turned the old way right. The source is muted: the feed carries the camera's microphone, which would double the
owner's own. Their other scenes are not touched; the source can be added to any of them ("Add existing").

The feed's address is ROOM_CAMERA_RTSP in .env. It holds the login of a view-only account on the camera ("obs",
made 2026-12-01), not the admin one, because OBS keeps the address in its scene file and writes it to its logs.
Measured that day: 2880 by 1616, H.264, about 20 frames a second, AAC sound; RTMP is closed on the camera.

OBS must be closed: it writes its scene file when it exits. While the stream runs, tell Jarvis "streaming on"
(room_camera.stream), or he turns the camera for his own looks.
"""
import copy
import datetime
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SCENE = 'Room camera'
SOURCE = 'Room camera feed'   # OBS keeps sources and scenes in one list of names: the two must differ
FEED = (2880, 1616)     # the camera's main stream, as it arrives
OBS = Path(os.environ.get('APPDATA', '')) / 'obs-studio'
PLACING = ('rot', 'pos', 'pos_rel', 'scale', 'scale_rel')   # what item() decides about where the feed sits
COMMON = {'prev_ver': 0, 'mixers': 0, 'sync': 0, 'flags': 0, 'volume': 1.0, 'balance': 0.5, 'enabled': True,
          'muted': False, 'push-to-mute': False, 'push-to-mute-delay': 0, 'push-to-talk': False,
          'push-to-talk-delay': 0, 'hotkeys': {}, 'deinterlace_mode': 0, 'deinterlace_field_order': 0,
          'monitoring_type': 0, 'private_settings': {}}


def collection():
    """The scene collection OBS has open: the one named in user.ini, else the only one there is."""
    import configparser
    scenes = OBS / 'basic' / 'scenes'
    ini = configparser.RawConfigParser(strict=False)
    try:
        ini.read(OBS / 'user.ini', encoding='utf-8-sig')
        named = scenes / (ini.get('Basic', 'SceneCollectionFile', fallback='') + '.json')
        if named.is_file():
            return named
    except configparser.Error:
        pass
    files = sorted(scenes.glob('*.json'))
    if len(files) != 1:
        sys.exit(f"I can't tell which OBS scene collection to use: {[f.name for f in files] or 'none found'}.")
    return files[0]


def media_settings(url):
    return {'is_local_file': False, 'input': url, 'input_format': '', 'ffmpeg_options': 'rtsp_transport=tcp',
            'reconnect_delay_sec': 2, 'buffering_mb': 1, 'hw_decode': True, 'clear_on_media_end': False,
            'restart_on_activate': False, 'close_when_inactive': False}


def item(source_uuid, canvas, feed=FEED):
    """The feed as large as fits the canvas, in the middle of it."""
    width, height = canvas
    scale = min(width / feed[0], height / feed[1])
    pos = {'x': round((width - feed[0] * scale) / 2, 2), 'y': round((height - feed[1] * scale) / 2, 2)}
    return {'name': SOURCE, 'source_uuid': source_uuid, 'visible': True, 'locked': False, 'rot': 0.0,
            'scale_ref': {'x': float(width), 'y': float(height)}, 'align': 5, 'bounds_type': 0, 'bounds_align': 0,
            'bounds_crop': False, 'crop_left': 0, 'crop_top': 0, 'crop_right': 0, 'crop_bottom': 0, 'id': 1,
            'group_item_backup': False, 'pos': pos,
            'pos_rel': {'x': (2 * pos['x'] - width) / height, 'y': (2 * pos['y'] - height) / height},
            'scale': {'x': scale, 'y': scale}, 'scale_rel': {'x': scale, 'y': scale},
            'bounds': {'x': 0.0, 'y': 0.0}, 'bounds_rel': {'x': 0.0, 'y': 0.0}, 'scale_filter': 'disable',
            'blend_method': 'default', 'blend_type': 'normal', 'show_transition': {'duration': 300},
            'hide_transition': {'duration': 300}, 'private_settings': {}}


def plan(data, url):
    """The scene collection with the camera in it, and what changed, in words. Doing it twice changes nothing."""
    data, changes = copy.deepcopy(data), []
    sources = data.setdefault('sources', [])
    canvas = (data.get('resolution') or {}).get('x', 1920), (data.get('resolution') or {}).get('y', 1080)
    source = next((s for s in sources if s.get('id') == 'ffmpeg_source' and s.get('name') == SOURCE), None)
    if source is None:
        source = dict(COMMON, name=SOURCE, uuid=str(uuid.uuid4()), id='ffmpeg_source', versioned_id='ffmpeg_source',
                      settings=media_settings(url), mixers=255, muted=True)
        sources.append(source)
        changes.append(f"a Media Source '{SOURCE}' on the camera's live feed, muted")
    elif source.get('settings', {}).get('input') != url:
        source['settings'] = dict(source.get('settings', {}), **media_settings(url))
        changes.append(f"the '{SOURCE}' source's feed address")
    placed = item(source['uuid'], canvas)
    for scene in (s for s in sources if s.get('id') == 'scene' and s.get('name') == SCENE):
        for old in scene.get('settings', {}).get('items', []):
            if old.get('source_uuid') == source['uuid'] and any(old.get(k) != placed[k] for k in PLACING):
                old.update({k: placed[k] for k in PLACING})
                changes.append(f"the feed in the '{SCENE}' scene, no longer turned (the camera stands upright)")
    if not any(s.get('id') == 'scene' and s.get('name') == SCENE for s in sources):
        other = next((s for s in sources if s.get('id') == 'scene'), {})
        scene = dict(COMMON, name=SCENE, uuid=str(uuid.uuid4()), id='scene', versioned_id='scene',
                     hotkeys={'OBSBasic.SelectScene': [], 'libobs.show_scene_item.1': [],
                              'libobs.hide_scene_item.1': []},
                     settings={'id_counter': 1, 'custom_size': False, 'items': [placed]})
        if other.get('canvas_uuid'):
            scene['canvas_uuid'] = other['canvas_uuid']
        sources.append(scene)
        data.setdefault('scene_order', []).append({'name': SCENE})
        changes.append(f"a scene '{SCENE}' with the feed filling the {canvas[0]} by {canvas[1]} canvas")
    return data, changes


def obs_running():
    import psutil
    return any((p.info.get('name') or '').lower() == 'obs64.exe' for p in psutil.process_iter(['name']))


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    url = os.getenv('ROOM_CAMERA_RTSP', '')
    if not url.startswith('rtsp://'):
        sys.exit("ROOM_CAMERA_RTSP isn't set in .env: the camera's feed address with its view-only login.")
    path = collection()
    planned, changes = plan(json.loads(path.read_text(encoding='utf-8')), url)
    print(f"OBS scene collection: {path}")
    if not changes:
        print("The room camera is already in it; nothing to change.")
        return
    for change in changes:
        print("  add:", change)
    if '--apply' not in sys.argv:
        print("Nothing written. Run again with --apply.")
        return
    if obs_running():
        sys.exit("OBS is open, and it writes its scene file when it closes. Close OBS and run this again.")
    backup = ROOT / 'data' / 'reports' / f"obs-room-camera-{datetime.datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(parents=True)
    shutil.copy2(path, backup / path.name)
    part = path.with_suffix('.part')
    part.write_text(json.dumps(planned, indent=4), encoding='utf-8')
    part.replace(path)
    again = plan(json.loads(path.read_text(encoding='utf-8')), url)[1]
    print(f"Written; the old file is in {backup}. Read back: {'as planned' if not again else 'NOT as planned'}.")


if __name__ == '__main__':
    main()
