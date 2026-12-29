#!/usr/bin/env bash
# Makes the MCOS signature, on your own computer:   bash tools/make-signing-key.sh [FOLDER]
#
#   FOLDER/mcos-signing-root.crt    public: goes into this repository as data/mcos-signing-root.crt
#   FOLDER/github-secret.txt        SECRET: goes into GitHub's secret MCOS_SIGNING_KEY, then delete it
#   FOLDER/KEEP-SECRET-root.key     SECRET: never leaves your computers. Locked with the password you choose
#
# The root is what computers trust, and it can only vouch for programs, not for websites. It signs the
# key that GitHub gets. Run this again (same folder, same password) for a new GitHub key when the old
# one runs out after 5 years; computers that trust MCOS keep trusting it.
set -euo pipefail
umask 077
folder=${1:-$HOME/mcos-signing}
command -v openssl >/dev/null || { echo "openssl is missing. On Arch: sudo pacman -S openssl"; exit 1; }
mkdir -p "$folder"
cd "$folder"
work=$(mktemp -d ./work.XXXXXX)
trap 'rm -rf "$work"' EXIT

root=KEEP-SECRET-root.key
password=${MCOS_ROOT_PASSWORD:-}
if [[ -z $password ]]; then
  if [[ -e $root ]]; then
    read -rsp "The password of your MCOS root key: " password; echo
  else
    read -rsp "Choose a password for the MCOS root key (you won't see it while typing): " password; echo
    read -rsp "The same password again: " again; echo
    [[ $password == "$again" ]] || { echo "The two passwords are different. Start again."; exit 1; }
  fi
  [[ -n $password ]] || { echo "It needs a password. Start again."; exit 1; }
fi
export MCOS_PASSWORD=$password

cat > "$work/openssl.cnf" <<'CNF'
[req]
prompt = no
distinguished_name = root_name
[root_name]
CN = MCOS Signing Root
O = MCOS
[github]
prompt = no
distinguished_name = github_name
[github_name]
CN = MCOS
O = MCOS
[root_ext]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
extendedKeyUsage = codeSigning
subjectKeyIdentifier = hash
[github_ext]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = codeSigning
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
CNF

if [[ ! -e $root ]]; then
  # (made under another name first, so a run that stops halfway doesn't leave half a root)
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:4096 -aes256 -pass env:MCOS_PASSWORD -out "$work/root.key" 2>/dev/null
  openssl req -x509 -new -sha256 -days 9125 -config "$work/openssl.cnf" -extensions root_ext \
    -key "$work/root.key" -passin env:MCOS_PASSWORD -out "$work/root.crt"
  mv "$work/root.crt" mcos-signing-root.crt
  mv "$work/root.key" "$root"
fi
openssl pkey -in "$root" -passin env:MCOS_PASSWORD -noout 2>/dev/null || { echo "That's not the password. Start again."; exit 1; }

openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$work/github.key" 2>/dev/null
openssl req -new -sha256 -config "$work/openssl.cnf" -section github -key "$work/github.key" -out "$work/github.csr"
openssl x509 -req -sha256 -days 1826 -in "$work/github.csr" -CA mcos-signing-root.crt -CAkey "$root" \
  -passin env:MCOS_PASSWORD -set_serial "0x$(openssl rand -hex 15)" -extfile "$work/openssl.cnf" -extensions github_ext \
  -out "$work/github.crt" 2>/dev/null
openssl verify -CAfile mcos-signing-root.crt "$work/github.crt" >/dev/null
openssl pkcs12 -export -inkey "$work/github.key" -in "$work/github.crt" -certfile mcos-signing-root.crt \
  -name MCOS -passout pass: -out "$work/github.p12"
openssl base64 -A -in "$work/github.p12" -out github-secret.txt
chmod 644 mcos-signing-root.crt

echo
echo "Done. In $PWD:"
echo "  mcos-signing-root.crt   public. Send this one to Claude, or put it in the repository as data/mcos-signing-root.crt"
echo "  github-secret.txt       secret. Paste all of it as MCOS_SIGNING_KEY on GitHub, then delete the file"
echo "  $root    secret. Keep it, with a copy on a USB stick. Never upload it or send it to anyone"
