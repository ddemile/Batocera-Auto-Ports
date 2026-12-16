from zipfile import ZipFile
import os
from json import loads, dumps
import subprocess
import xml.etree.ElementTree as ET
import xml.dom.minidom
import re
from dotenv import load_dotenv
from hashlib import sha256
import shutil
from pathlib import Path

load_dotenv()

def create_launch_script(manifest):
    return f"""# These events will be executed before the game begins.
# Read the current directory this script is being executed from and save to variable DIR.
DIR="$(dirname "$(readlink -f "$0")")"

# Change the current directory to that of the game's data folder.
cd "${{DIR}}/.data/{manifest["id"]}"

# Show the mouse cursor. It's a good idea to first show it when setting up the game, in case it's needed. 
unclutter-remote -s
source .venv/bin/activate
python {manifest["entryPoint"]}

# These events will be executed once the game terminates.
# Hide the mouse cursor as we are going back to ES.
unclutter-remote -h"""

def create_or_update_node(parent, tag, text):
    node = parent.find(tag)

    if node is not None:
        node.text = text
    else:
        ET.SubElement(parent, tag).text = text

PORTS_FOLDER = os.getenv("PORTS_FOLDER")
BUNDLES_FOLDER = os.getenv("BUNDLES_FOLDER")

bundles = os.listdir(BUNDLES_FOLDER)

print(f"[Bundle extractor] Ensuring images folder existence")
os.makedirs(os.path.join(PORTS_FOLDER, "images"), exist_ok=True)
print(f"[Bundle extractor] Ensuring cache folder existence")
os.makedirs(os.path.join(PORTS_FOLDER, "cache"), exist_ok=True)

for bundle in bundles:
    bundle_path = os.path.join(BUNDLES_FOLDER, bundle)

    gamelist_path = os.path.join(PORTS_FOLDER, "gamelist.xml")

    gamelist = ET.parse(gamelist_path)

    games = gamelist.findall("game")

    h256 = sha256()

    with open(bundle_path, 'rb') as bundle:
        h256.update(bundle.read())

    bundle_sha256 = h256.hexdigest()

    with ZipFile(bundle_path) as zip:
        try:
            contents = zip.read("batocera.json")

            manifest = loads(contents)

            id = manifest["id"]

            cache_file_path = os.path.join(PORTS_FOLDER, "cache", "checksums.json")

            if not os.path.exists(cache_file_path):
                with open(cache_file_path, 'w+') as cache_file:
                    cache_file.write("{}")

            should_update = True

            with open(cache_file_path, 'r+') as cache_file:
                cache = loads(cache_file.read())

                if id in cache and cache[id] == bundle_sha256:
                    should_update = False

                cache[id] = bundle_sha256

                cache_file.seek(0)
                cache_file.truncate(0)

                cache_file.write(dumps(cache))

            if not should_update:
                print(f"[{id}] No changes detected")
                continue

            print(f"[{id}] Deploying project")

            game_node = None

            for game in games:
                if game.findtext("path") == f"./{id}.sh":
                    game_node = game
                    break

            if game_node is None:
                game_node = ET.SubElement(gamelist.getroot(), "game")
                create_or_update_node(game_node, "path", f"./{id}.sh")

            create_or_update_node(game_node, "name", manifest["title"])

            project_path = os.path.join(PORTS_FOLDER, ".data", id)

            print(f"[{id}] Cleaning project directory")

            if os.path.exists(project_path):
                for file_name in os.listdir(project_path):
                    path = Path(os.path.join(project_path, file_name))

                    if path.is_file():
                        path.unlink()
                    else:
                        if file_name == ".venv":
                            continue

                        shutil.rmtree(path)
            else:
                os.makedirs(project_path, exist_ok=True)

            print(f"[{id}] Extracting bundle")

            zip.extractall(project_path)

            print(f"[{id}] Finished bundle extraction")

            venv_path = os.path.join(project_path, ".venv")

            if not os.path.exists(venv_path):
                print(f"[{id}] Creating virtual environment")
                subprocess.run(["python", "-m", "venv", ".venv"], cwd=project_path)
                print(f"[{id}] Finished virtual environment creation")

            print(f"[{id}] Reading and installing dependencies")

            process = subprocess.run(f". .venv/bin/activate && pip install -r requirements.txt", cwd=project_path, shell=True)

            if process.returncode == 0:
                print(f"[{id}] Installed dependencies")
            else:
                print(f"[{id}] Failed to install dependencies")

            original_dir = os.getcwd()

            os.chdir(project_path)

            logo_path = manifest["logoPath"]

            with open(logo_path, "rb") as source:
                data = source.read()

                destination_path = os.path.join(PORTS_FOLDER, "images", f"{id}.png")

                os.chdir(original_dir)

                with open(destination_path, "wb+") as destination:
                    destination.write(data)
                    print(f"[{id}] Copied {logo_path} to {destination_path}")

                    create_or_update_node(game_node, "image", f"./images/{id}.png")

            print(f"[{id}] Creating launch script")

            launch_script = create_launch_script(manifest)

            with open(os.path.join(PORTS_FOLDER, f"{id}.sh"), "w+") as launch_file:
                launch_file.write(launch_script)

            if not "mappings" in manifest:
                manifest["mappings"] = {}
            
            mappings = manifest["mappings"]
            
            if not "actions_player1" in mappings:
                mappings["actions_player1"] = []

            mappings["actions_player1"].insert(0, {
                "trigger": "start",
                "type": "key",
                "target": "KEY_ESC",
                "description": "START sends ESC"
            })

            with open(os.path.join(PORTS_FOLDER, f"{id}.sh.keys"), "w+") as keys_file:
                keys_file.write(dumps(mappings))

        except KeyError as e:
            print(e)
            print(f"Failed to read Batocera config file for {bundle_path}")

    gamelist.write(gamelist_path)

    with open(gamelist_path) as file:
        contents = re.sub(r">\s+<", "><", file.read())
        temp = xml.dom.minidom.parseString(contents)
        new = temp.toprettyxml()

    with open(gamelist_path, 'w') as file:
        file.write(new)