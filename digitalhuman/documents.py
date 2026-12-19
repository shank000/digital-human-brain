"""A user-selected attachment is evidence for one utterance. No raw document is stored in the room."""
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Literal
import base64
import re

from . import browse, perception
from .cloud import CloudError

Mode=Literal["read","text","ocr","layout","image_search","deep_image_search"]
PICTURES={".png",".jpg",".jpeg",".webp"}
DOCUMENTS={".pdf",".doc",".docx",".ppt",".pptx"}
DATA={".txt",".md",".csv",".json",".xlsx",".xls",".epub",".mobi"}
LABELS={"read":"图文阅读","text":"文字阅读","ocr":"逐页识字","layout":"版面识别",
        "image_search":"以图搜图","deep_image_search":"深度搜图"}


@dataclass(frozen=True)
class Attachment:
    name: str
    data: bytes=field(repr=False)
    mode: Mode
    question: str=field(repr=False)

    @property
    def tool(self):
        return "image_search" if self.mode.endswith("image_search") else "document"

    @property
    def label(self):
        return LABELS[self.mode]

    @classmethod
    def prepare(cls,name,content,mode,question):
        suffix=PurePath(name or "").suffix.lower()
        if not content or not suffix or suffix not in PICTURES|DOCUMENTS|DATA or mode not in LABELS:
            raise ValueError("请选择有内容的 PDF、Office 文档、文本、电子书或图片。")
        if mode.endswith("image_search") and suffix not in PICTURES:
            raise ValueError("以图搜图需要 PNG、JPEG 或 WebP 图片。")
        if mode in ("ocr","layout") and suffix in DATA:
            raise ValueError("逐页识别支持图片、PDF、Word 和 PPT。文本、表格和电子书请选择阅读。")
        if suffix in PICTURES:
            # Never forward the original filename, EXIF location or preview pixels outside the selected image.
            encoded,_=perception.image_input(content,document=True)
            content=base64.b64decode(encoded)
            suffix=".jpg"
        elif suffix==".pdf" and b"%PDF-" not in content[:1024]:
            raise ValueError("这份 PDF 的文件头无法识别。")
        if suffix in (".txt",".csv",".json",".md") and re.search(
                rb"(?:sk-[a-zA-Z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)",content):
            raise ValueError("文本中可能有密钥，已留在本机。请先移除密钥。")
        return cls("attachment"+suffix,content,mode,question)

    async def read(self,api):
        if self.tool=="image_search":
            picture="data:image/jpeg;base64,"+base64.b64encode(self.data).decode("ascii")
            messages=[{"role":"system","content":browse.REFERENCE_PROMPT+"不识别人物身份。"},
                {"role":"user","content":[
                    {"type":"text","text":"请直接使用图片进行以图搜图，核对构图或出处，标出网页来源。请勿把图片改成关键词搜索。"},
                    {"type":"image_url","image_url":{"url":picture}}]}]
            result=await api.consult(messages,web=True,deep=self.mode=="deep_image_search")
            kinds=[c["kind"] for c in result["calls"] if c["ok"]]
            refs=browse.selected(result["sources"])
            if not refs or not {"image_search","deep_image_search"}.intersection(kinds):
                return dict(state="未确认图片匹配",summary="没有以图搜图的完整结果。",
                            sources=[],kinds=kinds,fallback="仅观察到关键词搜索。" if kinds else "未收到检索回执。")
            return dict(state="检索完成",summary=browse.excerpt(result["text"]),sources=refs,kinds=kinds)
        if self.mode in ("ocr","layout"):
            purpose="text_recognition" if self.mode=="ocr" else "rich_layout_recognition"
            pages=await api.ocr(self.name,self.data,purpose)
            body="\n".join("第"+str(p["page"])+"页　"+p["text"] for p in pages if p["complete"] and p["text"].strip())
            if not body:
                raise CloudError("没有识别出完整的文字页。",422)
            flags=[]
            if not all(p["complete"] for p in pages):
                flags.append("跳过了未完整识别的页面")
            if len(body)>30000:
                flags.append("本次只读取了前 3 万字")
            content=body[:30000]
            if len(content)>1800:
                result=await api.consult([{"role":"system","content":browse.SCOPE+
                    "从逐页识别的材料中摘出与问题最有关的原句和页码。保持数据与限定条件。没有依据就标明。"},
                    {"role":"user","content":self.question+"\n逐页文字\n"+content}])
                content=result["text"]
            return dict(state="识别到文字",summary=browse.excerpt(content,1900),sources=[],
                        kinds=["ocr" if self.mode=="ocr" else "layout_ocr"],fallback="，".join(flags))
        purpose=("user_data" if PurePath(self.name).suffix in DATA else
                 "rich_layout_recognition" if self.mode=="read" else "text_recognition")
        text=await api.read_document(self.name,self.data,purpose,self.question)
        return dict(state="读到文件",summary=browse.excerpt(text,2300),sources=[],kinds=[purpose,"file_removed"])
