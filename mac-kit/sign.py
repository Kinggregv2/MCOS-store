"""Signs dist/NAME.app without a name behind it (there is no Apple developer account)."""
import os

from common import APP, run

# Signed again from the inside out: signing it all at once can leave a program inside a
# framework (Qt's web engine has one) changed after its framework was sealed, and a Mac calls
# an app like that "damaged".
frameworks = [os.path.join(d, n) for d, names, _ in os.walk(APP) for n in names
              if n.endswith(".framework") and not os.path.islink(os.path.join(d, n))]
for framework in sorted(frameworks, key=len, reverse=True):
    for d, names, _ in os.walk(framework):
        for n in names:
            if n.endswith(".app") and not os.path.islink(os.path.join(d, n)):
                run("codesign", "--force", "--sign", "-", os.path.join(d, n))
    run("codesign", "--force", "--sign", "-", framework)
run("codesign", "--force", "--sign", "-", APP)
run("codesign", "--verify", "--deep", "--strict", APP)
