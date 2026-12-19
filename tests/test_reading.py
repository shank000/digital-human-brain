"""Only measured Android motion can advance the reading cursor."""
from io import BytesIO
import xml.etree.ElementTree as ET

from PIL import Image,ImageDraw
import numpy as np
import pytest

from digitalhuman import android,navigation,reading


def scene(dy=0,seed=36):
    # Non-repeating rows of glyph-like strokes. Two real, shared viewports.
    img=Image.new("RGB",(540,1120),"white")
    pen=ImageDraw.Draw(img)
    rng=np.random.default_rng(seed)
    root=ET.Element("hierarchy")
    pkg=android.PACKAGES["reader"]
    for i in range(50):
        y=200+i*38-dy
        if 169<=y<=880:
            ET.SubElement(root,"node",{"package":pkg,"class":"android.widget.TextView",
                "bounds":f"[16,{y}][496,{y+30}]","text":"这是一行公开网页上的正文段落"+str(i)})
        row=rng.integers(0,15,116)
        if y<160 or y>=900:continue
        for j in range(116):
            if row[j]>4:
                pen.rectangle((18+j*4,y+4,19+j*4,y+24),fill="#232323")
    stream=BytesIO()
    img.save(stream,"PNG")
    xml=ET.tostring(root,encoding="unicode")
    mode,lines=android.inspect_tree(xml,pkg)
    return mode,"reader",lines,reading.checked(stream.getvalue(),lines)


def test_displacement_matches_public_content_not_changed_text():
    first=scene()
    after=scene(271)
    assert len(first[3].rows)>12
    assert reading.displacement(first[3],after[3],"up")==pytest.approx(271/1120,abs=.003)
    assert reading.displacement(after[3],first[3],"down")==pytest.approx(-271/1120,abs=.003)
    assert not reading.displacement(first[3],after[3],"down")
    assert navigation.verify({"move":"up"},first,after)
    large=scene(538)
    assert reading.displacement(first[3],large[3],"up")==pytest.approx(538/1120,abs=.002)
    assert not navigation.verify({"move":"down"},first,after)
    changed=(*after[:3],first[3])
    assert not navigation.verify({"move":"up"},first,changed)
    assert not reading.displacement(first[3],scene(226,488)[3],"up")
    assert not reading.displacement(first[3],None,"up")


def test_attention_tracks_real_rows_once_and_pauses_for_conversation():
    a=reading.Attention()
    token={}
    f=scene()[3]
    a.seen("reader",f,3)
    assert not a.public(token,12)
    a.advance(token,12,True,0)
    first=a.public(token,12)
    assert first and first["page"] and not first["change"] and "正文" not in str(first)
    a.seen("reader",f,4)
    a.advance(token,13,False,.6)
    assert not a.public(token,13)
    a.advance(token,18,True,.6)
    assert a.public(token,18)["end"]==pytest.approx(first["end"]+5)
    a.seen("reader",scene(271)[3],5,shift=.242)
    a.advance(token,21,True,0)
    next_page=a.public(token,21)
    assert next_page["offset"]>0 and next_page["change"]["previous"]==first["page"]
    assert not a.public({},21)
    a.seen("reader",None,6)
    assert not a.public(token,22)


def test_errors_and_offscreen_nodes_do_not_create_reading():
    pkg=android.PACKAGES["reader"]
    for text in ("网络错误","当前无网络", "网页无法打开","net::ERR_CONNECTION_RESET","验证码页面"):
        mode,lines=android.inspect_tree(f'<hierarchy><node package="{pkg}" text="{text}"/></hierarchy>',pkg)
        assert mode in ("page_error","private") and not lines
    image=Image.new("L",(540,1120),255)
    assert not reading.bands(np.asarray(image),[(31,270,501,801,62)])
