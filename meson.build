project('nauta',
  version: '0.7.2',
  meson_version: '>= 1.0',
  license: 'AGPL-3.0-or-later',
)

base_id = 'de.nexumia.Nauta'
# Nightly app next to the stable one (docs/release-channels.md).
nightly = get_option('profile') == 'development'
app_id = nightly ? base_id + '.Devel' : base_id

python = import('python').find_installation('python3')
pythondir = python.get_install_dir()

python.install_sources(
  'nauta/__init__.py',
  'nauta/__main__.py',
  'nauta/actions.py',
  'nauta/api.py',
  'nauta/artist.py',
  'nauta/background.py',
  'nauta/connection.py',
  'nauta/demo.py',
  'nauta/demo_local.py',
  'nauta/demo_metube.py',
  'nauta/demo_musicbrainz.py',
  'nauta/demo_sync.py',
  'nauta/discography.py',
  'nauta/discography_view.py',
  'nauta/downloads.py',
  'nauta/favourites.py',
  'nauta/find.py',
  'nauta/forgetting.py',
  'nauta/images.py',
  'nauta/keeping.py',
  'nauta/keyring.py',
  'nauta/layout_focus.py',
  'nauta/leftovers.py',
  'nauta/library.py',
  'nauta/main_page.py',
  'nauta/liked.py',
  'nauta/local_library.py',
  'nauta/local_handover.py',
  'nauta/local_merge.py',
  'nauta/local_music.py',
  'nauta/local_online.py',
  'nauta/local_pages.py',
  'nauta/local_scan.py',
  'nauta/local_state.py',
  'nauta/local_tags.py',
  'nauta/loudness.py',
  'nauta/lyrics.py',
  'nauta/main.py',
  'nauta/metube.py',
  'nauta/mpris.py',
  'nauta/musicbrainz.py',
  'nauta/nowplaying.py',
  'nauta/offline.py',
  'nauta/offline_button.py',
  'nauta/offline_entries.py',
  'nauta/offline_extras.py',
  'nauta/offline_fetch.py',
  'nauta/offline_finished.py',
  'nauta/offline_folder.py',
  'nauta/offline_folder_ui.py',
  'nauta/offline_jobs.py',
  'nauta/offline_list.py',
  'nauta/offline_manage.py',
  'nauta/offline_move.py',
  'nauta/offline_names.py',
  'nauta/offline_places.py',
  'nauta/offline_preferences.py',
  'nauta/offline_quality.py',
  'nauta/offline_requality.py',
  'nauta/offline_saving.py',
  'nauta/offline_store.py',
  'nauta/offline_sync.py',
  'nauta/offline_updates.py',
  'nauta/outbox.py',
  'nauta/outbox_sender.py',
  'nauta/pages.py',
  'nauta/phone_playlist_edit.py',
  'nauta/phone_playlists.py',
  'nauta/play_cache.py',
  'nauta/play_cache_ui.py',
  'nauta/play_history.py',
  'nauta/player.py',
  'nauta/release.py',
  'nauta/player_bar.py',
  'nauta/playlist_edit.py',
  'nauta/playlist_remove.py',
  'nauta/preferences.py',
  'nauta/qr.py',
  'nauta/qr_view.py',
  'nauta/queue_view.py',
  'nauta/quiet.py',
  'nauta/reader.py',
  'nauta/reorder.py',
  'nauta/resume.py',
  'nauta/route_login.py',
  'nauta/search_view.py',
  'nauta/selection.py',
  'nauta/server_order.py',
  'nauta/settings.py',
  'nauta/setup.py',
  'nauta/sleep.py',
  'nauta/stored.py',
  'nauta/smart.py',
  'nauta/smart_page.py',
  'nauta/smart_preferences.py',
  'nauta/smart_select.py',
  'nauta/swipe.py',
  'nauta/text.py',
  'nauta/transfer_row.py',
  'nauta/upload_list.py',
  'nauta/upload_login.py',
  'nauta/upload_scan.py',
  'nauta/upload_store.py',
  'nauta/upload_ui.py',
  'nauta/uploads.py',
  'nauta/widgets.py',
  'nauta/window.py',
  'nauta/ytmusic.py',
  subdir: 'nauta',
)
python.install_sources(
  'nauta/sync/__init__.py',
  'nauta/sync/attach.py',
  'nauta/sync/clock.py',
  'nauta/sync/devices.py',
  'nauta/sync/follower.py',
  'nauta/sync/join.py',
  'nauta/sync/join_link.py',
  'nauta/sync/link.py',
  'nauta/sync/preferences.py',
  'nauta/sync/socket.py',
  subdir: 'nauta/sync',
)
# The sync service's package (docs/connect.md): its queue rules are the
# protocol's, and the demo runs the service in the app.
python.install_sources(
  'server/nauta_sync/__init__.py',
  'server/nauta_sync/__main__.py',
  'server/nauta_sync/connect.py',
  'server/nauta_sync/groups.py',
  'server/nauta_sync/hub.py',
  'server/nauta_sync/navidrome.py',
  'server/nauta_sync/service.py',
  'server/nauta_sync/state.py',
  'server/nauta_sync/together.py',
  'server/nauta_sync/tokens.py',
  'server/nauta_sync/websocket.py',
  subdir: 'nauta_sync',
)
# Loaded next to the Python files, also from the source tree.
install_data('nauta/style.css', install_dir: pythondir / 'nauta')

conf = configuration_data()
conf.set('PYTHON', python.full_path())
conf.set('PYTHONDIR', get_option('prefix') / pythondir)
configure_file(
  input: 'data/nauta.in',
  output: 'nauta',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

config = configuration_data()
config.set('APP_ID', app_id)
config.set('BUILD_LABEL', get_option('build_label'))
configure_file(
  input: 'nauta/config.py.in',
  output: 'config.py',
  configuration: config,
  install: true,
  install_dir: pythondir / 'nauta',
)

if nightly
  # The stable files in data/ stay the only source; the nightly app gets
  # its own id and the name "Jukebox (Nightly)".
  sed = find_program('sed')
  variant = [sed, '-e', 's/' + base_id + '/' + app_id + '/g',
             '-e', 's/^Name=Jukebox$/Name=Jukebox (Nightly)/',
             '-e', 's|<name>Jukebox</name>|<name>Jukebox (Nightly)</name>|',
             '@INPUT@']
  desktop = configure_file(input: 'data' / base_id + '.desktop',
    output: app_id + '.desktop', command: variant, capture: true)
  metainfo = configure_file(input: 'data' / base_id + '.metainfo.xml',
    output: app_id + '.metainfo.xml', command: variant, capture: true)
else
  desktop = files('data' / base_id + '.desktop')
  metainfo = files('data' / base_id + '.metainfo.xml')
endif
install_data(desktop, install_dir: get_option('datadir') / 'applications')
install_data(metainfo, install_dir: get_option('datadir') / 'metainfo')
install_data('data/icons' / base_id + '.svg',
  install_dir: get_option('datadir') / 'icons/hicolor/scalable/apps',
  rename: app_id + '.svg')

desktop_file_validate = find_program('desktop-file-validate', required: false)
if desktop_file_validate.found()
  test('validate-desktop', desktop_file_validate, args: [desktop])
endif
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  test('validate-metainfo', appstreamcli,
    args: ['validate', '--no-net', metainfo])
endif
