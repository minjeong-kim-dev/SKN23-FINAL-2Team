import os

src = r"c:\Users\Playdata\Desktop\SKN23-FINAL-2TEAM\SKN23-FINAL\SKN23-FINAL-2TEAM\backend\services\agents\piping\sub\mapping.py"
dst = r"c:\Users\Playdata\Desktop\SKN23-FINAL-2TEAM\SKN23-FINAL\SKN23-FINAL-2TEAM\backend\services\agents\electric\sub\mapping.py"

with open(src, "r", encoding="utf-8") as f:
    text = f.read()

text = text.replace("piping", "electric")
text = text.replace("Piping", "Electric")
text = text.replace("Pipe", "Elec")
text = text.replace("배관", "전기")
text = text.replace('MappingRule.domain == "electric"', 'MappingRule.domain == "elec"')

os.makedirs(os.path.dirname(dst), exist_ok=True)
with open(dst, "w", encoding="utf-8") as f:
    f.write(text)

print("success!")
