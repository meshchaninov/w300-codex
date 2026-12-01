"""Change only the Entertainment label/title to Codex in the phone's own XML."""
import re
import xml.etree.ElementTree as ET

def codex_menu(original):
    before=ET.fromstring(original)
    elements=before.findall('.//element[@id="Entertainment"]')
    if len(elements)!=1: raise ValueError('Expected one Entertainment menu entry')
    menu=elements[0]
    name=menu.find('label[@type="name"]')
    title=menu.find('menu/label[@type="title"]')
    if any(x is None or x.get('textid')!='MENU_ENTERTAINMENT_TXT' for x in (name,title)):
        raise ValueError('Unexpected Entertainment menu layout')
    pattern=rb'<label\s+type="(name|title)"\s+textid="MENU_ENTERTAINMENT_TXT"\s*/>'
    modified,count=re.subn(pattern,lambda m:b'<label type="'+m[1]+b'"><text>Codex</text></label>',original)
    if count!=2: raise ValueError('Expected exactly two label replacements')
    for label in (name,title):
        del label.attrib['textid']
        ET.SubElement(label,'text').text='Codex'
    if ET.tostring(before)!=ET.tostring(ET.fromstring(modified)):
        raise ValueError('Unexpected XML changes')
    return modified
