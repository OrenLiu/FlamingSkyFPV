"""静态模型逐帧直渲（flight.py render_scene 抽取，飞行/编辑器两页共用）。

spike 结论（screens/base.py 注记）：显示列表回放在 Mesa 失效，静态模型
须每帧直渲；rend_cached 使顶点拆分与 VAO/VBO 仅首次建立。"""


def render_static(models) -> None:
    for model in models:
        for face in model.faces:
            surface = face.surface
            if surface.is_dirty():
                surface.update()
            surface.use()
            surface.rend_cached(face.mode, face.vertex)
            surface.unuse()
