"""Print the ArUco corner-marker bit patterns used in ocram/typst/omr.typ (`marker-bits`).

The markers are drawn by Typst from these patterns; this script is only
needed to regenerate them (e.g. to change dictionary or IDs).

    python ocram/make_markers.py

Each marker is a 6x6 grid (4x4 data bits plus a black border), written
row by row from the top, 1 = black.
"""

import cv2

DICTIONARY = cv2.aruco.DICT_4X4_50
# Marker ID for each corner: top-left, top-right, bottom-right, bottom-left
CORNER_IDS = {"tl": 0, "tr": 1, "br": 2, "bl": 3}


def bits(marker_id: int) -> str:
    dictionary = cv2.aruco.getPredefinedDictionary(DICTIONARY)
    img = cv2.aruco.generateImageMarker(dictionary, marker_id, 6)  # 1 px per cell
    return "".join("1" if px < 128 else "0" for px in img.flatten())


if __name__ == "__main__":
    print("#let marker-bits = (")
    for corner, marker_id in CORNER_IDS.items():
        print(f'  "{bits(marker_id)}",   // ID {marker_id}, {corner}')
    print(")")
