#!/usr/bin/env python3
"""settings.py: everything about whose Kit this is, read from one file. Standard library only.

`instance.json` beside this file (or the file KIT_INSTANCE names) holds it; `instance.example.json` shows every line. No
other file of the Kit names a person, a machine, a folder or a course. With no file at all the Kit still runs: the library
and the model are then given on the command line, recordings are transcribed on this machine, and no one is told apart by voice.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))


def read(path=None):
    try:
        with open(path or os.environ.get("KIT_INSTANCE") or os.path.join(HERE, "instance.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except OSError:
        return {}
    except ValueError as ex:
        raise SystemExit("instance.json could not be read: %s" % ex)


def folder(d, key):
    """A path from the settings: `~` is the home folder, and a path that is not absolute is beside the settings file."""
    p = d.get(key)
    if not p:
        return None
    p = os.path.expanduser(str(p))
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(os.environ.get("KIT_INSTANCE") or os.path.join(HERE, "instance.json"))), p))


def cache(*parts):
    """A folder for work in progress, outside the Kit and the library. It is made if it is not there."""
    p = os.path.join(os.path.expanduser("~/.cache"), *parts)
    os.makedirs(p, exist_ok=True)
    return p
