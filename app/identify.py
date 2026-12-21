"""Before starting stations, fingerprint the local public identity over USB."""
from meshtastic.serial_interface import SerialInterface
from radio import fingerprint

if __name__ == "__main__":
    device = SerialInterface(devPath="/dev/radio")
    try:
        user = device.getMyUser()
        print("Model", user["hwModel"])
        print("Node", f"{device.myInfo.my_node_num:08x}")
        print("Pin", fingerprint(user["publicKey"]))
    finally:
        device.close()
