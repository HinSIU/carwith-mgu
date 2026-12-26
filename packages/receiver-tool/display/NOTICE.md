# Display Adapter Source Notice

`factory-bridge.c` and the prebuilt `payload/display/factory-bridge.so` are
derived from the GPL-3.0-only CarLife native bridge in
JackieZ123430/mgu-carlife-plus (v0.4.15 baseline), which was validated against
the P18_23w44.2-1-3 firmware targeted by this project.

The file is retained here for GPL-3.0 source availability and firmware baseline
auditing. It is loaded only through the project's own systemd drop-in for the
OEM `carlife.service`, and can be removed by uninstalling the receiver tool.
