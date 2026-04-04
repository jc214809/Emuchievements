import base64
from datetime import datetime
import json
import logging
import math
import os
import subprocess
import decky_plugin

logging.basicConfig(
	filename="/tmp/emuchievements.log",
	format='[Emuchievements] %(asctime)s %(levelname)s %(message)s',
	filemode='w+',
	force=True
)
logger = logging.getLogger()
logger.setLevel(logging.DEBUG)  # can be changed to logging.DEBUG for debugging issues

def png_to_grayscale(png_data):
    import zlib
    import struct as st
    
    def paeth(a, b, c):
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        elif pb <= pc:
            return b
        return c
    
    if png_data[:8] != b'\x89PNG\r\n\x1a\n':
        return png_data
    
    pos = 8
    width = height = 0
    color_type = 0
    chunks = []
    
    while pos < len(png_data):
        ln = st.unpack('>I', png_data[pos:pos+4])[0]
        ct = png_data[pos+4:pos+8]
        cd = png_data[pos+8:pos+8+ln]
        chunks.append((ct, cd))
        if ct == b'IHDR':
            width = st.unpack('>I', cd[0:4])[0]
            height = st.unpack('>I', cd[4:8])[0]
            color_type = cd[9]
        if ct == b'IEND':
            break
        pos += 12 + ln
    
    if color_type not in (2, 6):
        return png_data
    
    idat_data = b''.join(cd for ct, cd in chunks if ct == b'IDAT')
    raw = zlib.decompress(idat_data)
    
    bpp = 4 if color_type == 6 else 3
    pixels = [[0] * (width * bpp) for _ in range(height)]
    idx = 0
    
    for y in range(height):
        filter_type = raw[idx]
        idx += 1
        row = list(raw[idx:idx + width * bpp])
        idx += width * bpp
        
        for x in range(width * bpp):
            a = row[x - bpp] if x >= bpp else 0
            b = pixels[y - 1][x] if y > 0 else 0
            c = pixels[y - 1][x - bpp] if y > 0 and x >= bpp else 0
            
            if filter_type == 1:
                row[x] = (row[x] + a) % 256
            elif filter_type == 2:
                row[x] = (row[x] + b) % 256
            elif filter_type == 3:
                row[x] = (row[x] + (a + b) // 2) % 256
            elif filter_type == 4:
                row[x] = (row[x] + paeth(a, b, c)) % 256
        
        pixels[y] = row
    
    for y in range(height):
        for x in range(width):
            p = x * bpp
            g = int(0.299 * pixels[y][p] + 0.587 * pixels[y][p+1] + 0.114 * pixels[y][p+2])
            pixels[y][p] = pixels[y][p+1] = pixels[y][p+2] = g
    
    out = bytearray()
    for y in range(height):
        out.append(0)
        out.extend(pixels[y])
    
    def make_chunk(t, d):
        return st.pack('>I', len(d)) + t + d + st.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    
    ihdr = [cd for ct, cd in chunks if ct == b'IHDR'][0]
    new_idat = zlib.compress(bytes(out), 9)
    return b'\x89PNG\r\n\x1a\n' + make_chunk(b'IHDR', ihdr) + make_chunk(b'IDAT', new_idat) + make_chunk(b'IEND', b'')

class Plugin:
	packet_size: int = 1000
	length: int = 0
	buffer: str = ""
	async def start_write_config(self, length, packet_size = 1000) -> None:
		Plugin.buffer = ""
		Plugin.length = length
		Plugin.packet_size = packet_size

	async def write_config(self, index, data) -> None:
		Plugin.buffer += data
		if index >= Plugin.length - 1:
			Plugin.length = 0
			config = json.loads(Plugin.buffer)
			Plugin.buffer = ""
			with open(os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "settings.json"), "w") as f:
				json.dump(config, f, indent="\t")

	async def start_read_config(self, packet_size = 1000) -> int:
		Plugin.buffer = ""
		Plugin.length = 0
		Plugin.packet_size = packet_size
		with open(os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "settings.json"), "r") as f:
			config = json.load(f)
			Plugin.buffer = json.dumps(config, indent="\t")
			Plugin.length = math.ceil(len(Plugin.buffer) / float(Plugin.packet_size))
			return Plugin.length

	async def read_config(self, index) -> str:
		if index < Plugin.length - 1:
			return Plugin.buffer[index * Plugin.packet_size : (index + 1) * Plugin.packet_size]
		else:
			Plugin.length = 0
			config =  Plugin.buffer[index * Plugin.packet_size :]
			Plugin.buffer = ""
			return config

	async def hash(self, path: str) -> str:
		# lib = ctypes.CDLL(f"{helpers.get_homebrew_path(helpers.get_home_path(helpers.get_user()))}/plugins/{plugin}/bin/Emuchievements.so")
		# hash = lib.hash
		# hash.argtypes = [ctypes.c_char_p]
		# hash.restype = ctypes.c_char_p
		# return hash(path.encode('utf-8'))

		# return os.popen(
		# 	f"'{os.path.join(decky_plugin.DECKY_PLUGIN_DIR, 'bin', 'hash')}' \"{path}\"").read().strip()

		# Fix PyInstaller Library Issue as Per: https://github.com/xXJSONDeruloXx/Decky-Framegen/
		clean_env = os.environ.copy()
		clean_env["LD_LIBRARY_PATH"] = ""

		cmd = [
			os.path.join(decky_plugin.DECKY_PLUGIN_DIR, "backend", "hash"),
			path
		]
    
		# Run the command and capture its output
		result = subprocess.run(
			cmd,
			env=clean_env,
			capture_output=True,
			text=True,  # This decodes stdout and stderr as strings
			check=True  # This raises an exception if the command fails
		)

		# Return the stripped output
		return result.stdout.strip()

	

	def _rtc_to_unix(self, ticks):
		if ticks < 1000000000000:
			return 0
		seconds = ticks / 1000000
		epoch_offset = 62135596800
		return int(seconds - epoch_offset)

	def _get_game_id(self, launch_option):
		if "%RPCS3_GAMEID%:" in launch_option:
			return launch_option.split("%RPCS3_GAMEID%:")[1].split('"')[0]
		return None

	async def is_rpcs3_game(self, launch_option: str) -> bool:
		try:
			logger.debug(f"is_rpcs3_game called: {launch_option}")
			result = " --command=rpcs3 " in launch_option or "rpcs3" in launch_option.lower()
			logger.debug(f"is_rpcs3_game result: {result}")
			return result
		except Exception as e:
			logger.error(f"is_rpcs3_game error: {e}")
			return False

	async def get_home_path(self) -> str:
		return os.path.expanduser("~")

	async def get_rpcs3_trophies(self, hdd0: str, launch_option: str) -> dict:
		import struct
		import re
		import hashlib

		def get_rarity(trophy_type, tid, game_id):
			base = {"P": 5, "G": 20, "S": 50, "B": 80}.get(trophy_type, 80)
			
			# Random offset from hash
			seed = hashlib.md5(f"{game_id}_{tid}".encode()).hexdigest()
			offset = (int(seed[:8], 16) % 30) - 15
			
			# Decrease by trophy ID (higher ID = rarer, -0.5% per trophy)
			tid_penalty = min(tid * 0.5, 30)  # Cap at -30%
			
			return (max(1, min(99, base + offset - tid_penalty)) /1.012)
    		
		logger.debug(f"get_rpcs3_trophies called: hdd0={hdd0}, launch_option={launch_option}")
		
		if not await self.is_rpcs3_game(launch_option):
			logger.debug("Not an RPCS3 game")
			return None

		game_id = self._get_game_id(launch_option)
		logger.debug(f"Game ID: {game_id}")

		if not game_id:
			logger.debug("No game ID found")
			return None

		tropdir = os.path.join(hdd0, "game", game_id, "TROPDIR")
		logger.debug(f"Trophy dir: {tropdir}")

		if not os.path.exists(tropdir):
			logger.debug("Trophy dir does not exist")
			return None

		try:
			trophy_string = os.listdir(tropdir)[0]
			logger.debug(f"Trophy string: {trophy_string}")
			trophy_folder = os.path.join(hdd0, "home", "00000001", "trophy", trophy_string)
			trophy_path = os.path.join(trophy_folder, "TROPCONF.SFM")

			# Read XML as text
			with open(trophy_path, 'r', encoding='utf-8') as f:
				xml_content = f.read()

			# Extract title
			title_match = re.search(r'<title-name>([^<]+)</title-name>', xml_content)
			title = title_match.group(1) if title_match else "RPCS3 Game"

			# Parse unlocks from TROPUSR.DAT
			progress_path = os.path.join(trophy_folder, "TROPUSR.DAT")
			with open(progress_path, 'rb') as f:
				data = f.read()

			unlocks = {}
			i = 0
			while i < len(data) - 48:
				entry_type = struct.unpack('>I', data[i:i+4])[0]
				if entry_type == 6:
					entry_size = struct.unpack('>I', data[i+4:i+8])[0]
					if entry_size == 0x60:
						trophy_id = struct.unpack('>I', data[i+16:i+20])[0]
						trophy_state = struct.unpack('>I', data[i+20:i+24])[0]
						trophy_ts = struct.unpack('>Q', data[i+32:i+40])[0]
						if trophy_id < 1000:
							unlocks[trophy_id] = {
								"unlocked": trophy_state != 0,
								"timestamp": self._rtc_to_unix(trophy_ts) if trophy_state != 0 else 0
							}
							i += 0x70
							continue
				i += 4

			# Parse trophies using regex
			achievements = {}
			num_awarded_total = 0

			trophy_pattern = r'<trophy id="(\d+)" hidden="(yes|no)" ttype="([PGSB])"[^>]*>\s*<name>([^<]*)</name>\s*<detail>([^<]*)</detail>'
			
			for match in re.finditer(trophy_pattern, xml_content):
				tid = int(match.group(1))
				hidden = match.group(2) == "yes"
				trophy_type = match.group(3)
				name = match.group(4)
				detail = match.group(5)
				
				unlock_info = unlocks.get(tid, {"unlocked": False, "timestamp": 0})
				points = {"P": 50, "G": 25, "S": 10, "B": 5}.get(trophy_type, 5)
				num_awarded_rarity = get_rarity(trophy_type, tid, trophy_string)  # Use trophy_string as game_id
				
				from datetime import datetime
				date_earned = None
				if unlock_info["unlocked"] and unlock_info["timestamp"] > 0:
					date_earned = datetime.utcfromtimestamp(unlock_info["timestamp"]).isoformat()

				# str_image = ""
				# png_path = os.path.join(trophy_folder, f"TROP{tid:03d}.PNG")
				# if os.path.exists(png_path):
				# 	try:
				# 		with open(png_path, 'rb') as img_file:
				# 			img_data = base64.b64encode(img_file.read()).decode('utf-8')
				# 			str_image = f"data:image/png;base64,{img_data}"
				# 	except Exception as e:
				# 		logger.error(f"Image error for trophy {tid}: {e}")
				# 		str_image = ""

				str_image = ""
				png_path = os.path.join(trophy_folder, f"TROP{tid:03d}.PNG")
				if os.path.exists(png_path):
					try:
						with open(png_path, 'rb') as img_file:
							img_data = img_file.read()
						
						if not unlock_info["unlocked"]:
							img_data = png_to_grayscale(img_data)
						
						str_image = f"data:image/png;base64,{base64.b64encode(img_data).decode('utf-8')}"
					except Exception as e:
						logger.error(f"Image error for trophy {tid}: {e}")
						str_image = ""

				achievements[str(tid)] = {
					"ID": tid,
					"Title": name,
					"Description": detail,
					"Points": points,
					"BadgeName": f"TROP{tid:03d}",
					"NumAwarded": num_awarded_rarity,
					"NumAwardedHardcore": 0,
					"DisplayOrder": tid,
					"DateEarned": date_earned,
					"DateEarnedHardcore": None,
					"strImage": str_image, # os.path.join(trophy_folder, f"TROP{tid:03d}.PNG"),
					"bHidden": hidden,
				}

				if unlock_info["unlocked"]:
					num_awarded_total += 1

			logger.debug(f"Returning trophies: total={len(achievements)}, awarded={num_awarded_total}")
			
			return {
				"ID": 0,
				"Title": title,
				"ConsoleID": 999,
				"ConsoleName": "PlayStation 3",
				"NumAchievements": len(achievements),
				"NumAwardedToUser": num_awarded_total,
				"NumAwardedToUserHardcore": 0,
				"NumDistinctPlayersCasual": 100,
				"Achievements": achievements
			}
		except Exception as e:
			logger.error(f"Error in get_rpcs3_trophies: {e}")
			return None

	async def reset(self) -> None:
		Plugin.length = 0
		Plugin.buffer = ""
		Plugin.packet_size = 1000

	# Asyncio-compatible long-running code, executed in a task when the plugin is loaded
	async def _main(self):
		if not os.path.exists(os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "settings.json")):
			with open(os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "settings.json"), "w") as f:
				json.dump({
					"username": "",
					"api_key": "",
					"cache": {
						"ids": {}
					},
					"hidden": False
				}, f, indent="\t")


	async def _unload(self):
		pass

	async def _migration(self):
		decky_plugin.migrate_settings(
			os.path.join(decky_plugin.DECKY_HOME, "settings", "emuchievements.json"))
		if os.path.exists(os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "emuchievements.json")):
			os.rename(os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "emuchievements.json"),
					os.path.join(decky_plugin.DECKY_PLUGIN_SETTINGS_DIR, "settings.json"))
