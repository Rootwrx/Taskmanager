pkgname=taskmanager-qt
pkgver=1.0
pkgrel=2
pkgdesc="Qt task manager for Linux with processes, services and startup apps"
arch=('any')
url="https://github.com/Rootwrx/Taskmanager"
depends=('python' 'pyside6' 'python-psutil' 'polkit' 'hicolor-icon-theme')

package() {
    local app="$pkgdir/usr/share/$pkgname"
    for file in taskman.py sysmon.py pages.py services.py taskman.svg; do
        install -Dm644 "$startdir/$file" "$app/$file"
    done
    install -Dm644 "$startdir/taskman.svg" \
        "$pkgdir/usr/share/icons/hicolor/scalable/apps/taskman.svg"

    install -Dm755 /dev/stdin "$pkgdir/usr/bin/taskmanager" <<EOF
#!/bin/sh
exec /usr/bin/python /usr/share/$pkgname/taskman.py "\$@"
EOF

    install -Dm644 /dev/stdin "$pkgdir/usr/share/applications/taskman.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Task Manager
Comment=View and manage processes, services and startup apps
Exec=taskmanager
Icon=/usr/share/$pkgname/taskman.svg
Categories=System;Monitor;
Keywords=htop;process;kill;cpu;memory;
StartupWMClass=taskman
EOF
}
