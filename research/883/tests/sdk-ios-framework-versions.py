"""Compare pinned public iOS frameworks by binary hash, plist version, and declared API."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import plistlib
from urllib.request import urlopen

COMPONENTS = ("PlaudBleSDK", "PlaudDeviceBasicSDK", "PlaudWiFiSDK")
SOURCES = {
    "native": ("Plaud-AI/plaud-sdk-public", "bdd0f1fe74547b8bb5ea1ff88e8ea3faab06a405", "sdk/ios", False),
    "Flutter": ("Plaud-AI/embedded-flutter", "6b464003d3691b5e1292ea314d362a4bfaf69e23",
                "plugins/plaud_sdk/ios/Frameworks", True),
    "React Native": ("Plaud-AI/embedded-react-native", "42d6e9248e75eb79d6d1ad60f6581aaf8f001430",
                     "modules/plaud-sdk/ios/Frameworks", True),
    "Capacitor": ("Plaud-AI/embedded-capacitor", "2a1c899602ac073eb00cae46a8e96c4ebcd6bc0d",
                  "ios/PlaudPlugin/Frameworks", True),
    "Bounce": ("leo-6C656F/Bounce-App", "2412335dfa0a8eae618d5d536e0f78621cdf6976", "sdk/ios", False),
}

def fetch(repo, commit, file):
    with urlopen(f"https://raw.githubusercontent.com/{repo}/{commit}/{file}", timeout=24) as response:
        return response.read()


def inspect(source, component):
    repo, commit, base, wrapped = source
    directory = (f"{base}/{component}.xcframework/ios-arm64" if wrapped else base)
    root = f"{directory}/{component}.framework"
    binary = fetch(repo, commit, f"{root}/{component}")
    assert binary.startswith((b"!<arch>\n", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"))
    info = plistlib.loads(fetch(repo, commit, f"{root}/Info.plist"))
    header = fetch(repo, commit, f"{root}/Headers/{component}-Swift.h")
    version = info.get("CFBundleShortVersionString", "?")
    build = info.get("CFBundleVersion", "?")
    if component == "PlaudDeviceBasicSDK":
        model = b"PlaudDeviceModel" in header and b"isSupportedDeviceWithSn:" in header
        configuration = b"supportedModels:" in header
        declared_api = f"model predicate={model}, model configuration={configuration}"
    else:
        declared_api = ""
    return version, build, sha256(binary).hexdigest(), declared_api


with ThreadPoolExecutor(max_workers=8) as pool:
    jobs = {(label, component): pool.submit(inspect, source, component)
            for label, source in SOURCES.items() for component in COMPONENTS}
    for (label, component), job in jobs.items():
        version, build, digest, declared_api = job.result()
        print(f"{label} {component}: CFBundleShortVersionString={version}, CFBundleVersion={build}, SHA-256={digest}")
        if declared_api:
            print(f"  {declared_api}")
