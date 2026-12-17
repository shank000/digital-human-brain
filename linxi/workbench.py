"""Python expression practice. Interpret a small, finite grammar over our own
integer inputs. The model never has a Python runtime, imports or host objects.
"""
import ast
import operator
from dataclasses import dataclass

OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
     ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,
     ast.Lt:operator.lt,ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge,
     ast.Eq:operator.eq,ast.NotEq:operator.ne}
FUNCTIONS={"abs":abs,"min":min,"max":max,"sum":sum,"len":len}
NODES=(ast.Expression,ast.Name,ast.Load,ast.Constant,ast.BinOp,ast.USub,ast.UAdd,
       ast.UnaryOp,ast.Compare,ast.IfExp,ast.Call,ast.Subscript,*OPS)


@dataclass(frozen=True)
class Exercise:
    name:str
    problem:str
    hint:str
    cases:tuple
    target:object

    def check(self,code):
        names=self.cases[0].keys()
        try:
            if not 1<=len(code)<=128 or not code.isascii() or "#" in code:
                raise ValueError("写一行简短的 Python 表达式，不带说明或注释。")
            tree=ast.parse(code,mode="eval")
            nodes=list(ast.walk(tree))
            if len(nodes)>60:
                raise ValueError("先把表达式写短一些。")
            for node in nodes:
                if type(node) not in NODES:
                    raise ValueError("这次练习只支持基础运算、条件、下标和指定函数。")
                if isinstance(node,ast.Name) and node.id not in names and node.id not in FUNCTIONS:
                    raise ValueError("有未提供的变量。")
                if isinstance(node,ast.Call) and (not isinstance(node.func,ast.Name)
                        or node.func.id not in FUNCTIONS or node.keywords or not 1<=len(node.args)<=3):
                    raise ValueError("只能使用练习列出的函数和普通参数。")
                if isinstance(node,ast.Constant) and (type(node.value) is not int or abs(node.value)>100000):
                    raise ValueError("这里只能使用小整数常量。")
                if isinstance(node,ast.Compare) and len(node.ops)!=1:
                    raise ValueError("每次比较两个数。")
            for case in self.cases:
                expected=self.target(**case)
                result=value(tree.body,case)
                if type(result) is not int or result!=expected:
                    return False,f"输入 {case}，算出 {result}，应为 {expected}。"
        except ValueError as exc:
            return False,str(exc)[:106]
        except (IndexError,KeyError,TypeError,SyntaxError,ArithmeticError,RecursionError):
            return False,"检查变量、下标和算式，特别留意空序列和除数。"
        return True,f"{len(self.cases)} 组输入都算对了。"


def value(node,inputs):
    def part(item):
        return value(item,inputs)
    def integer(item):
        n=part(item)
        if type(n) is not int or abs(n)>10**8:
            raise ValueError("中间结果需要是范围内的整数。")
        return n
    if isinstance(node,ast.Name):
        return inputs[node.id]
    if isinstance(node,ast.Constant):
        return node.value
    if isinstance(node,ast.UnaryOp):
        return integer(node.operand)*(-1 if isinstance(node.op,ast.USub) else 1)
    if isinstance(node,ast.BinOp):
        return OPS[type(node.op)](integer(node.left),integer(node.right))
    if isinstance(node,ast.Compare):
        return OPS[type(node.ops[0])](integer(node.left),integer(node.comparators[0]))
    if isinstance(node,ast.IfExp):
        return part(node.body if part(node.test) else node.orelse)
    if isinstance(node,ast.Subscript):
        return part(node.value)[integer(node.slice)]
    if isinstance(node,ast.Call):
        return FUNCTIONS[node.func.id](*(part(x) for x in node.args))
    raise ValueError("未支持的表达式。")


def cases(**fields):
    return tuple(dict(zip(fields,row)) for row in zip(*fields.values(),strict=True))


# Each pair shares a concept, not a solution. Later recall uses the other task.
LESSONS=(
    (Exercise("秒数","输入非负整数 m 分钟和 s 秒，求总秒数。","用 * 乘，再用 + 合并同一单位。",
              cases(m=[0,1,3,20,59,120],s=[7,0,48,10,59,1]),lambda m,s:m*60+s),
     Exercise("总时长","输入非负整数 d 天和 h 小时，求总小时数。","把天换成小时。",
              cases(d=[0,1,3,20,59,120],h=[2,0,13,7,20,23]),lambda d,h:d*24+h)),
    (Exercise("装盒","n 支笔每 6 支装一盒，要装完至少需要几盒？n 是非负整数。","// 向下整除。想想余下的几支放哪。",
              cases(n=[0,1,5,6,7,12,23,100]),lambda n:(n+5)//6),
     Exercise("排版","n 张照片每页排 4 张，最少需要几页？n 是非负整数。","整除前考虑不足一页的余量。",
              cases(n=[0,1,4,5,8,13,39,101]),lambda n:(n+3)//4)),
    (Exercise("调色","把整数 x 限制在 0 到 255 之间，越界取就近边界。","min 和 max 可以组合。",
              cases(x=[-3,0,1,154,255,256,412]),lambda x:max(0,min(255,x))),
     Exercise("音量","整数 v 是当前音量，变化量 delta 也为整数。调整后不能低于 0 或高于 100。","先求调整后的值，再套边界。",
              cases(v=[0,10,30,45,88,99,100],delta=[-1,4,-60,-10,3,8,0]),lambda v,delta:max(0,min(100,v+delta)))),
    (Exercise("平均数","整数序列 xs 非空时求平均值向下取整，空时返回 0。","试试 sum、len 和 a if 条件 else b。",
              cases(xs=[[],[2],[2,3],[-8,1,2],[4,3,90,9]]),lambda xs:sum(xs)//len(xs) if xs else 0),
     Exercise("温差","xs 是若干次整数温度，求最大温差，没有读数就返回 0。","先判断是否有记录，极值可用 max 和 min。",
              cases(xs=[[],[4],[4,9,3],[-9,-2],[1,22,-5,6]]),lambda xs:max(xs)-min(xs) if xs else 0))
)



class Formula:
    """Finite numerical expressions for generated instruments and parametric drawings.

    Inputs are plain numbers or internal one-dimensional samples. No Python
    objects, source files, attributes, indexing, allocation or dynamic calls.
    """
    def __init__(self,source):
        import numpy as np
        if (not isinstance(source,str) or not source.isascii() or not 1<=len(source)<=240
                or any(c in source for c in "#;\n\r\0")):
            raise ValueError("每个坐标写成单行算式，最多 240 字符。")
        self.ops={k:OPS[k] for k in (ast.Add,ast.Sub,ast.Mult,ast.Mod)}
        self.ops[ast.Div]=operator.truediv
        self.functions=dict(sin=np.sin,cos=np.cos,sqrt=np.sqrt,abs=np.abs,min=np.minimum,max=np.maximum)
        try:
            tree=ast.parse(source.strip(),mode="eval")
        except (SyntaxError,ValueError,RecursionError) as exc:
            raise ValueError("语法有误，只写表达式。") from exc
        if sum(1 for _ in ast.walk(tree))>224:raise ValueError("请缩短算式。")
        def compile_node(n):
            if type(n) is ast.Constant and type(n.value) in (int,float) and abs(n.value)<=10000:
                return lambda scope:float(n.value)
            if type(n) is ast.Name and n.id in ("u","t","k","pi"):
                return lambda scope:scope[n.id]
            if type(n) is ast.UnaryOp and type(n.op) in (ast.UAdd,ast.USub):
                child=compile_node(n.operand)
                return child if type(n.op) is ast.UAdd else lambda scope:-child(scope)
            if type(n) is ast.BinOp and type(n.op) in self.ops:
                left,right=compile_node(n.left),compile_node(n.right)
                fn=self.ops[type(n.op)]
                return lambda scope:fn(left(scope),right(scope))
            if (type(n) is ast.Call and type(n.func) is ast.Name and n.func.id in self.functions and
                    not n.keywords and len(n.args)==(2 if n.func.id in ("min","max") else 1)):
                fn=self.functions[n.func.id]
                args=[compile_node(item) for item in n.args]
                return lambda scope:fn(*(a(scope) for a in args))
            raise ValueError("只允许给出的变量、数字、四则运算、取余和三角函数等指定函数。")
        self.fn=compile_node(tree.body)

    def __call__(self,u,t=0.,k=0.):
        import numpy as np
        try:
            with np.errstate(all="raise",under="ignore"):
                out=self.fn(dict(u=u,t=t,k=k,pi=np.pi))
            if np.all(np.isfinite(out)) and np.max(np.abs(out))<=1.e7:return out
        except (ValueError,TypeError,ArithmeticError):
            pass
        raise ValueError("检查除数、根号和运算范围，输出必须是有限的数。")
