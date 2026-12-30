blueprints = custom_target(
  'blueprints',
  input: files(
    'ui/dialogs/add_pages_dialog.blp',
    'ui/dialogs/certificates_page.blp',
    'ui/dialogs/extract_pages_dialog.blp',
    'ui/dialogs/image_progress.blp',
    'ui/dialogs/merge_dialog.blp',
    'ui/dialogs/more_languages_page.blp',
    'ui/dialogs/print_dialog.blp',
    'ui/dialogs/recognize_text_dialog.blp',
    'ui/dialogs/reduce_size_dialog.blp',
    'ui/dialogs/save_as_dialog.blp',
    'ui/dialogs/sign_dialog.blp',
    'ui/dialogs/timestamp_servers_page.blp',
    'ui/document_header.blp',
    'ui/main_menu.blp',
    'ui/page_entry.blp',
    'ui/preferences_dialog.blp',
    'ui/sidebar/sidebar.blp',
    'ui/welcome_page.blp',
    'ui/window.blp',
    'ui/zoom_controls.blp',
  ),
  output: '.',
  command: [find_program('blueprint-compiler'), 'batch-compile', '@OUTPUT@', '@CURRENT_SOURCE_DIR@', '@INPUT@'],
  # blueprint-compiler reads the blueprints, written in UTF-8, in the system's encoding, which on Windows is another:
  # Python's UTF-8 mode, for it alone (Penfold itself is tested without it, as people run it).
  env: {'PYTHONUTF8': '1'},
)

gnome.compile_resources(
  'penfold',
  'penfold.gresource.xml',
  dependencies: blueprints,
  gresource_bundle: true,
  install: true,
  install_dir: pkgdatadir,
)

install_subdir(
  'icons/hicolor',
  install_dir: get_option('datadir') / 'icons',
)

install_data(
  f'@app_id@.gschema.xml',
  install_dir: get_option('datadir') / 'glib-2.0' / 'schemas',
)

i18n.merge_file(
  input: f'@app_id@.desktop.in',
  output: f'@app_id@.desktop',
  type: 'desktop',
  po_dir: '../po',
  install: true,
  install_dir: get_option('datadir') / 'applications',
)

i18n.merge_file(
  input: f'@app_id@.metainfo.xml.in',
  output: f'@app_id@.metainfo.xml',
  po_dir: '../po',
  install: true,
  install_dir: get_option('datadir') / 'metainfo',
)
