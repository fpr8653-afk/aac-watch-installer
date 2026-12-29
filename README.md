# AAC Watch Installer — macOS beta 0.2.2
A free standalone AAC Watch installer for one specific supported watch. This is an early beta, not a certified medical device or a replacement for a person's established AAC system. It has been tested on the developer's Apple silicon Mac and one physical supported watch, including verified backup, installation and full restore; further independent hardware and operating-system testing is needed.

## Requirements
- Apple silicon Mac (arm64), macOS 27.3 or later. Tested on macOS 27.3.1 only; Intel Macs and older macOS versions are not supported by this build.
- Exact Waveshare ESP32-S3-Touch-AMOLED-2.06 watch with compatible ESP32-S3 chip, 32 MiB flash and the expected compatible flash hardware; encrypted or secure-boot flash is refused. This is not a general watch installer.
- USB data cable, reliable power, and sufficient free disk space for at least two complete 32 MiB backups and the verification files. Keep another working method of communication available.

## Install and protect your existing data
Download the exact matching installer and verify its SHA-256 against the official release checksums. Open the notarised DMG or extract the ZIP in Finder. Do not disable ordinary macOS security settings. The original tested installer still carries a Private RC label in its bundle; the published use case is a limited beta. Begin with Check exact firmware package and Run safe simulation before connecting a watch.

Only connect a watch that you own or have permission to change, and positively identify its exact model. USB enumeration alone cannot prove the model. Select the correct watch if several devices are connected. Read the Yes/No warning: installation replaces the existing firmware, boards and settings. Do not approve if uncertain. The installer creates two separately verified full backups and rechecks the device and original state before erasing. Keep the cable connected and power uninterrupted while it writes, verifies and reboots. Progress and ETA are approximate; a transfer is not complete until verification and reboot finish.

Backups contain your own watch data. Keep them privately and securely on your computer or another protected location. Do not send them or unredacted logs to public support forums. Restore uses the original verified backup from the same physical watch and requires separate confirmation, full readback verification and restart. If an operation fails, keep the watch connected and follow the recovery guidance; do not arbitrarily retry with different firmware or force an erase. Contact the developer via the official website: https://aaccommunicator.com/

## Source and rights
This is the corresponding standalone installer source archive for the exact 0.2.2 candidate. Original installer code is GPL-2.0-or-later; see COPYRIGHT.md and COPYING. Upstream dependency sources and their original notices are included. Separate AAC Communicator and watch firmware source are not included. Build instructions are in BUILD.md. Public use remains a limited beta; Apple notarisation is an operating-system security check, not a clinical or general safety certification.
