# Builds the ACC-SYN-2026-003 fixtures that need Windows tools: an Access .mdb (Jet 4)
# and a synthesized-speech .wav. (.msg files are written by acc003.py itself.) Writes to generator/fixtures_003/.
# acc003.py copies these into the corpus, so Linux rebuilds reuse them unchanged.
# Jet is 32-bit only, so run it from 32-bit PowerShell:
#   %WINDIR%\SysWOW64\WindowsPowerShell\v1.0\powershell.exe -ExecutionPolicy Bypass -File generator\acc003_windows_fixtures.ps1
# All content is invented.
$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot 'fixtures_003'
New-Item -ItemType Directory -Force $out | Out-Null

# ---------------------------------------------------------------- Access .mdb
$mdb = Join-Path $out 'HMWC_catalog_1998.mdb'
if (Test-Path $mdb) { Remove-Item $mdb }
$cat = New-Object -ComObject ADOX.Catalog
$cat.Create("Provider=Microsoft.Jet.OLEDB.4.0;Data Source=$mdb;Jet OLEDB:Engine Type=5") | Out-Null
$cn = $cat.ActiveConnection
$cn.Execute("CREATE TABLE Objects (CatalogNo TEXT(20), ObjectName TEXT(80), Culture TEXT(60), Collector TEXT(60), YearAcquired INT, Location TEXT(40), NagpraStatus TEXT(40))") | Out-Null
$rows = @(
  "'1911.04.001','Pipe bag, quilled','Plains (attributed)','J. Harlow',1911,'Restricted room','Repatriated 2018'",
  "'1911.04.002','Pipe bag, beaded','Plains (attributed)','J. Harlow',1911,'Restricted room','Repatriated 2018'",
  "'1938.11.014','Shell gorget','Unknown','WPA survey 11VR207',1938,'Restricted room','Funerary object - consultation'",
  "'1964.02.007','Ceramic jar, cord-marked','Late Woodland','R. Ostrander',1964,'Bay 4 shelf 2','Funerary object - consultation'",
  "'1972.08.003','Woven basket','Pomo (attributed)','Estate of M. Gill',1972,'Bay 2 shelf 6','Not subject'",
  "'1985.01.022','Carved mask','Baule','Gift of T. Okafor',1985,'Gallery 3','Not applicable'",
  "'1990.06.001','Tapa cloth','Tongan','Purchase',1990,'Textile storage','Not applicable'",
  "'1996.03.010','Plaster cast, Venus (Melos)','Greek (copy)','Art Dept transfer',1996,'Gallery 1','Not applicable'"
)
foreach ($r in $rows) { $cn.Execute("INSERT INTO Objects VALUES ($r)") | Out-Null }
$cn.Close()

# ---------------------------------------------------------------- speech .wav
Add-Type -AssemblyName System.Speech
$tts = New-Object System.Speech.Synthesis.SpeechSynthesizer
$wav = Join-Path $out 'OralHistory_Marsh_2019_excerpt.wav'
$tts.SetOutputToWaveFile($wav)
$tts.Speak("This is an oral history interview with Evelyn Marsh, curator of collections at the Harlan Museum of World Cultures, recorded in May 2019. When I arrived in 1997 the museum still had human remains on open shelves in the basement, with no consultation at all. The first thing we did was move them to a locked room and stop photographing them. The second was write to every nation we could identify.")
$tts.SetOutputToNull(); $tts.Dispose()

Get-ChildItem $out | Select-Object Name, Length | Format-Table -AutoSize

# ---------------------------------------------------------------- Outlook .pst (separate step)
# Run from normal 64-bit PowerShell. Start Outlook in a throwaway profile with no mail account
# first, so nothing from a real mailbox can end up in the file:
#   & "C:\Program Files (x86)\Microsoft Office\Root\Office16\OUTLOOK.EXE" /PIM SyntheticPST
# then attach with [Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application'),
# AddStoreEx(<fixtures_003>\Marsh_mail_archive_2015-2019.pst, 2), add the folders
# 'NAGPRA correspondence' and 'Exhibits', create the five MailItems listed in acc003.py with
# Folder.Items.Add(0) + Save(), and finish with RemoveStore(root) and Quit().
