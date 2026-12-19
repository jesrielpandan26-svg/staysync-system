"""JsonStorage: reads and writes one JSON file safely."""
import json
import os
import shutil
import tempfile


class StorageError(Exception):
    """Raised when a data file is damaged, so we never overwrite it with nothing."""


class JsonStorage:
    """Saves and loads a list of records (dicts) in one JSON file."""

    def __init__(self, file_path: str):
        """Remember the file path and create an empty file if it is missing."""
        self._file_path = file_path
        # Ensure the file exists immediately upon instantiation
        os.makedirs(os.path.dirname(self._file_path) or ".", exist_ok=True)
        if not os.path.exists(self._file_path):
            self.save([])

    def load(self) -> list:
        """Read the file and return its records as a list of dicts.

        Raises StorageError if the file is damaged (not valid JSON).
        """
        try:
            with open(self._file_path, 'r', encoding='utf-8') as file:
                records = json.load(file)
        except FileNotFoundError:
            return []                      # file was deleted while running: treat as empty
        except json.JSONDecodeError:
            # Keep a copy of the damaged file and stop, instead of returning []
            # (an empty list would be saved on the next write and erase everything).
            backup = self._file_path + ".damaged"
            shutil.copyfile(self._file_path, backup)
            raise StorageError(
                f"{os.path.basename(self._file_path)} is damaged. "
                f"A copy was saved as {os.path.basename(backup)}. "
                f"Fix or delete the file, then restart.")
        else:
            # else: runs only when the try block raised NO exception
            return records

    def save(self, records: list) -> None:
        """Write all records to the file, replacing what was there."""
        # Write to a temp file first, then swap it in. If the program stops in the
        # middle of writing, the old file is still intact.
        folder = os.path.dirname(self._file_path) or "."
        fd, tmp_path = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as file:
                json.dump(records, file, indent=4)
            os.replace(tmp_path, self._file_path)
        finally:
            # finally: ALWAYS runs, error or not. After a successful swap the temp
            # file is already gone; after an error we delete the leftover.
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
