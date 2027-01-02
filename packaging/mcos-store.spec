Name:           mcos-store
Version:        %{?store_version}%{!?store_version:0.1.0}
Release:        1%{?dist}
Summary:        App store for MC OS
License:        GPL-3.0-or-later
URL:            https://github.com/Kinggregv2/MCOS-store
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  desktop-file-utils
Requires:       python3
Requires:       python3-pyqt6
Requires:       polkit
Requires:       dnf
Requires:       glib2
Requires:       libnotify
BuildRequires:  systemd-rpm-macros
# keeps the GitHub sign-in in KDE Wallet (else a private file in the home folder)
Recommends:     python3-keyring

%description
Install and update apps made for MC OS, from the MCOperatingSystem organization
on GitHub.

%prep
%autosetup

%build

%install
install -Dm755 src/mcos-store %{buildroot}%{_bindir}/mcos-store
install -Dm755 src/mcos-store-helper %{buildroot}%{_libexecdir}/mcos-store-helper
install -Dm755 src/mcos-store-update-helper %{buildroot}%{_libexecdir}/mcos-store-update-helper
install -Dm755 src/mcos-store-autoupdate %{buildroot}%{_libexecdir}/mcos-store-autoupdate
install -Dm644 src/mcos_store_admin.py %{buildroot}%{_datadir}/mcos-store/mcos_store_admin.py
install -Dm644 src/mcos_store_catalog.py %{buildroot}%{_datadir}/mcos-store/mcos_store_catalog.py
install -Dm644 src/mcos_store_extensions.py %{buildroot}%{_datadir}/mcos-store/mcos_store_extensions.py
install -Dm644 src/mcos_store_github.py %{buildroot}%{_datadir}/mcos-store/mcos_store_github.py
install -Dm755 src/mcos-store-check %{buildroot}%{_datadir}/mcos-store/mcos-store-check
install -Dm644 -t %{buildroot}%{_userunitdir} data/mcos-store-check.service data/mcos-store-check.timer
# on for every user (looks for updates every hour)
mkdir -p %{buildroot}%{_userunitdir}/timers.target.wants
ln -s ../mcos-store-check.timer %{buildroot}%{_userunitdir}/timers.target.wants/mcos-store-check.timer
echo rpm > %{buildroot}%{_datadir}/mcos-store/system
install -Dm644 data/no-cover.png %{buildroot}%{_datadir}/mcos-store/no-cover.png
install -Dm644 data/mcos-store.desktop %{buildroot}%{_datadir}/applications/mcos-store.desktop
install -Dm644 data/mcos-store.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/mcos-store.svg
install -Dm644 data/org.mcos.store.policy %{buildroot}%{_datadir}/polkit-1/actions/org.mcos.store.policy
install -Dm644 data/org.mcos.store.update.policy %{buildroot}%{_datadir}/polkit-1/actions/org.mcos.store.update.policy

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/mcos-store.desktop

%files
%license LICENSE
%doc README.md
%{_bindir}/mcos-store
%{_libexecdir}/mcos-store-helper
%{_libexecdir}/mcos-store-update-helper
%{_libexecdir}/mcos-store-autoupdate
%{_datadir}/mcos-store/
%{_datadir}/applications/mcos-store.desktop
%{_datadir}/icons/hicolor/scalable/apps/mcos-store.svg
%{_userunitdir}/mcos-store-check.service
%{_userunitdir}/mcos-store-check.timer
%{_userunitdir}/timers.target.wants/mcos-store-check.timer
%{_datadir}/polkit-1/actions/org.mcos.store.policy
%{_datadir}/polkit-1/actions/org.mcos.store.update.policy
