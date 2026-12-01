"""编辑器 3D 覆盖层绘制（3.2）：原生 GL 线与贴地参考图 quad。

自带极简 shader（位置+颜色/UV+透明度），跟随编辑器自算 view/proj
（与 race.project_marker 同式）。资源生命周期：enter/reload 创建、
exit dispose；imgui 帧中禁止创建（App 约定）。"""
import ctypes
import logging

import glm

log = logging.getLogger(__name__)
import pygame
from OpenGL.GL import (glActiveTexture, glAttachShader, glBindBuffer,
                       glBindTexture, glBindVertexArray, glBlendFunc, glBufferData,
                       glBufferSubData, glCompileShader, glCreateProgram,
                       glCreateShader, glDeleteBuffers, glDeleteProgram,
                       glDeleteShader, glDeleteTextures, glDeleteVertexArrays,
                       glDisable, glDrawArrays, glEnable,
                       glEnableVertexAttribArray, GLfloat, glGenBuffers,
                       glGenTextures, glGenVertexArrays, glGetUniformLocation,
                       glGetProgramInfoLog, glGetProgramiv,
                       glGetShaderInfoLog, glGetShaderiv, glLineWidth,
                       glLinkProgram, glShaderSource,
                       glTexImage2D, glTexParameteri, glUniform1f,
                       glUniformMatrix4fv, glUseProgram, glVertexAttribPointer,
                       GL_ARRAY_BUFFER, GL_BLEND, GL_COMPILE_STATUS,
                       GL_DEPTH_TEST, GL_DYNAMIC_DRAW, GL_FALSE, GL_FLOAT,
                       GL_LINES, GL_LINEAR, GL_LINK_STATUS,
                       GL_ONE_MINUS_SRC_ALPHA, GL_RGBA, GL_SRC_ALPHA,
                       GL_STATIC_DRAW, GL_TEXTURE0, GL_TEXTURE_2D,
                       GL_TEXTURE_MAG_FILTER, GL_TEXTURE_MIN_FILTER,
                       GL_TRIANGLES, GL_UNSIGNED_BYTE, GL_VERTEX_SHADER,
                       GL_FRAGMENT_SHADER)

_VS_LINE = """#version 330 core
layout (location=0) in vec3 aPos;
layout (location=1) in vec4 aCol;
uniform mat4 uVP;
out vec4 vCol;
void main() { gl_Position = uVP * vec4(aPos, 1.0); vCol = aCol; }"""

_FS_LINE = """#version 330 core
in vec4 vCol;
out vec4 Frag;
void main() { Frag = vCol; }"""

_VS_QUAD = """#version 330 core
layout (location=0) in vec3 aPos;
layout (location=1) in vec2 aUV;
uniform mat4 uVP;
out vec2 vUV;
void main() { gl_Position = uVP * vec4(aPos, 1.0); vUV = aUV; }"""

_FS_QUAD = """#version 330 core
in vec2 vUV;
out vec4 Frag;
uniform sampler2D uTex;
uniform float uOpacity;
void main() {
    vec4 c = texture(uTex, vUV);
    Frag = vec4(c.rgb, c.a * uOpacity);
}"""


def _check_shader(sh, what: str) -> None:
    """查 shader 编译状态；GL 编译失败不置错误位（不查则静默坏程序）"""
    if glGetShaderiv(sh, GL_COMPILE_STATUS) != 1:
        raise RuntimeError(f"{what} 编译失败:\n{glGetShaderInfoLog(sh)}")


def _compile(vs_src: str, fs_src: str) -> int:
    """编译链接着色器程序；失败抛 RuntimeError（调用方弹窗/日志）。
    缘由：GL 的编译/链接失败不置错误位（glGetError 不报），必须显式
    查 COMPILE_STATUS/LINK_STATUS，否则拿到静默坏程序，冒烟难定位。"""
    vs = glCreateShader(GL_VERTEX_SHADER)
    glShaderSource(vs, vs_src)
    glCompileShader(vs)
    _check_shader(vs, "顶点着色器")
    fs = glCreateShader(GL_FRAGMENT_SHADER)
    glShaderSource(fs, fs_src)
    glCompileShader(fs)
    _check_shader(fs, "片段着色器")
    prog = glCreateProgram()
    glAttachShader(prog, vs)
    glAttachShader(prog, fs)
    glLinkProgram(prog)
    if glGetProgramiv(prog, GL_LINK_STATUS) != 1:
        raise RuntimeError(f"程序链接失败:\n{glGetProgramInfoLog(prog)}")
    glDeleteShader(vs)
    glDeleteShader(fs)
    return prog


class LinePainter:
    """动态 GL_LINES 批绘：顶点 (x,y,z,r,g,b,a)，7 float/点。"""

    def __init__(self, capacity: int = 4096):
        self.capacity = capacity
        self._prog = _compile(_VS_LINE, _FS_LINE)
        self._uVP = glGetUniformLocation(self._prog, "uVP")
        self._vao = glGenVertexArrays(1)
        self._vbo = glGenBuffers(1)
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        glBufferData(GL_ARRAY_BUFFER, capacity * 14 * ctypes.sizeof(GLfloat),
                     None, GL_DYNAMIC_DRAW)
        stride = 7 * ctypes.sizeof(GLfloat)
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(0))
        glEnableVertexAttribArray(1)
        glVertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(3 * ctypes.sizeof(GLfloat)))
        glBindVertexArray(0)

    def draw(self, segments: list, view, proj, width: float = 1.5,
             depth: bool = True) -> None:
        """segments：扁平 float 列表（每线 14 个分量=2 顶点×7）。
        超容量静默截断（编辑器规模远低于 4096 线）。"""
        n = min(len(segments) // 14, self.capacity)
        if n == 0:
            return
        vp = proj * view
        glUseProgram(self._prog)
        glUniformMatrix4fv(self._uVP, 1, GL_FALSE,
                           glm.value_ptr(vp))
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        glBufferSubData(GL_ARRAY_BUFFER, 0,
                        (ctypes.c_float * (n * 14))(*segments[:n * 14]))
        glLineWidth(width)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        if not depth:
            glDisable(GL_DEPTH_TEST)     # 最上层模式（参考图专用线）
        glDrawArrays(GL_LINES, 0, n * 2)
        if not depth:
            glEnable(GL_DEPTH_TEST)
        glBindVertexArray(0)
        glUseProgram(0)
        # GL_ARRAY_BUFFER 必须显式归零：pyimgui 的 PygameRenderer 是固定管
        # 线后端（客户端数组指针），非零绑定时 glVertexPointer 等的指针会被
        # 解读为该 VBO 内偏移 → imgui 整帧画空（编辑器 UI 全部消失的根因；
        # 飞行页 HUD 不走本路径故无恙）。glBindVertexArray(0) 不还原 buffer 绑定
        glBindBuffer(GL_ARRAY_BUFFER, 0)

    def dispose(self):
        glDeleteBuffers(1, [int(self._vbo)])
        glDeleteVertexArrays(1, [int(self._vao)])
        glDeleteProgram(int(self._prog))


class QuadPainter:
    """贴地参考图 quad：中心/yaw/世界尺寸/透明度/最上层。"""

    def __init__(self):
        self._prog = _compile(_VS_QUAD, _FS_QUAD)
        self._uVP = glGetUniformLocation(self._prog, "uVP")
        self._uOp = glGetUniformLocation(self._prog, "uOpacity")
        self._tex = None
        self._vao = glGenVertexArrays(1)
        self._vbo = glGenBuffers(1)
        glBindVertexArray(self._vao)
        glBindBuffer(GL_ARRAY_BUFFER, self._vbo)
        # 两三角形 quad：pos(3)+uv(2)，5 float/点；yaw 在 draw 时 CPU 侧旋
        verts = (-0.5, 0.0, -0.5, 0.0, 0.0, 0.5, 0.0, -0.5, 1.0, 0.0,
                 0.5, 0.0, 0.5, 1.0, 1.0, -0.5, 0.0, -0.5, 0.0, 0.0,
                 0.5, 0.0, 0.5, 1.0, 1.0, -0.5, 0.0, 0.5, 0.0, 1.0)
        glBufferData(GL_ARRAY_BUFFER, len(verts) * ctypes.sizeof(GLfloat),
                     (ctypes.c_float * len(verts))(*verts), GL_STATIC_DRAW)
        stride = 5 * ctypes.sizeof(GLfloat)
        glEnableVertexAttribArray(0)
        glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(0))
        glEnableVertexAttribArray(1)
        glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, stride,
                              ctypes.c_void_p(3 * ctypes.sizeof(GLfloat)))
        glBindVertexArray(0)

    def load(self, path) -> bool:
        """图片 → GL 纹理（仿 cover_cache：pygame 解码 + 归位单元 0）"""
        try:
            surf = pygame.image.load(str(path))
            data = pygame.image.tostring(surf, "RGBA")
            w, h = surf.get_size()
            glActiveTexture(GL_TEXTURE0)
            self._tex = int(glGenTextures(1))
            glBindTexture(GL_TEXTURE_2D, self._tex)
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA,
                         GL_UNSIGNED_BYTE, data)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            return True
        except Exception as e:
            # 打日志防哑失败（曾因漏 import glBindTexture 被 NameError
            # 静默吞掉：贴图从未上传、参考图只剩选中线框）
            log.warning("参考图纹理加载失败: %s: %s", path, e)
            self._tex = None
            return False

    def draw(self, center, yaw, size, opacity, top, view, proj) -> None:
        if self._tex is None:
            return
        # 顶点是单位 quad；世界变换并入 uVP（S·R·T 左乘 view·proj）
        q = glm.angleAxis(glm.radians(yaw), glm.vec3(0, 1, 0))
        m = glm.translate(glm.mat4(1.0), glm.vec3(*center)) * glm.mat4(q) \
            * glm.scale(glm.mat4(1.0), glm.vec3(size[0], 1.0, size[1]))
        glUseProgram(self._prog)
        vp = proj * view * m   # 存局部再 value_ptr（链式临时对象指针会失效）
        glUniformMatrix4fv(self._uVP, 1, GL_FALSE,
                           glm.value_ptr(vp))
        glUniform1f(self._uOp, opacity)
        glBindVertexArray(self._vao)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        if top:
            glDisable(GL_DEPTH_TEST)
        glBindTexture(GL_TEXTURE_2D, self._tex)
        glDrawArrays(GL_TRIANGLES, 0, 6)
        if top:
            glEnable(GL_DEPTH_TEST)
        glBindVertexArray(0)
        glUseProgram(0)

    def dispose(self):
        if self._tex is not None:
            glDeleteTextures([self._tex])
        glDeleteBuffers(1, [int(self._vbo)])
        glDeleteVertexArrays(1, [int(self._vao)])
        glDeleteProgram(int(self._prog))
