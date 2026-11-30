"""Windows capture worker for the ticket queue. The agent starts this only for an approved ticket."""
import sys

from PIL import ImageGrab


if __name__ == "__main__":
    with ImageGrab.grab(all_screens=False) as image:
        image.save(sys.stdout.buffer, format="PNG")
