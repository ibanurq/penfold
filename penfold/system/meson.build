install_data(
  '__init__.py',
  'certificate_stores.py',
  'connections.py',
  'diagnostics.py',
  'file_types.py',
  'files.py',
  'focus.py',
  'folders.py',
  'fonts.py',
  'localization.py',
  'opening.py',
  'own_processes.py',
  'programs.py',
  'sandbox.py',
  install_dir: pkgdatadir / 'penfold' / 'system',
)

subdir('shared')
# Only the own code of the system Penfold is built for.
if host_machine.system() == 'windows'
  subdir('windows')
else
  subdir('linux')
endif
