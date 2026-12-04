# Synthetic torch fixture

This Flit project builds a small pure-Python wheel with a stub module, standard
dependencies, extras, platform markers, and fictional accelerator packages.
The repacking tests compare its wheel metadata with this project and verify
that each configured change preserves the remaining metadata and files.
