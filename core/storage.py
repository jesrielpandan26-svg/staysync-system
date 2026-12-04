import json
import os

class JsonStorage:
    def __init__(self, file_path: str):
        self._file_path = file_path
        # Ensure the file exists immediately upon instantiation
        os.makedirs(os.path.dirname(self._file_path), exist_ok=True)
        if not os.path.exists(self._file_path):
            self.save([])

    def load(self) -> list:
        try:
            with open(self._file_path, 'r') as file:
                return json.load(file)
        except json.JSONDecodeError:
            return []

    def save(self, records: list) -> None:
        with open(self._file_path, 'w') as file:
            json.dump(records, file, indent=4)