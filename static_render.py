"""静态模型渲染与实例合并（flight.py render_scene 抽取，飞行/编辑器共用）。

spike 结论（screens/base.py 注记）：显示列表回放在 Mesa 失效，静态模型
须每帧直渲；rend_cached 使顶点拆分与 VAO/VBO 仅首次建立。

merge_static（赛道物件双问题修复）：编辑器放置的物件在飞行侧曾按
「每物件一 Model + 独立表面实例」加载——每实例各自解析 OBJ、编译着色器
程序，逐帧逐面 use/update/unuse，物件数一多帧预算肉眼可见劣化。合并：
同材质实例的顶点按 T·R·S 烘焙进世界系（物件在飞行中恒静态，变换可
预计算），表面实例共享（同材质一次绘制调用），全部面收进单 Model
（引擎文档 Model.__init__ 明示「建议将场景中的面组合成尽量少的模型」）。
"""
import glm
import soup3D


def render_static(models) -> None:
    for model in models:
        for face in model.faces:
            surface = face.surface
            if surface.is_dirty():
                surface.update()
            surface.use()
            surface.rend_cached(face.mode, face.vertex)
            surface.unuse()


def merge_static(instances):
    """静态实例烘焙合并：instances = [(base_model, pos, quat, size)] → Model。

    每实例顶点按「pos + q·(v·size)」烘焙（与 Model.get_model_mat 的
    T·R·S 同式）；法线随旋转 q 变换并归一化（不随缩放分量加权——引擎
    PBR VS 端 normalMatrix 语义下逐顶点归一化，烘焙端同构）。同基模型的
    同名面（同材质）合并进单个输出面：表面实例共享、顶点顺序拼接
    （triangle_b 不相连三角形，拼接恒合法）。quat 为 glm 序 (w,x,y,z)，
    非单位四元数归一化（渲染侧 Model.turn_quat 底层同构）。零法线保持
    零（open_obj 对无 vn 的 OBJ 填 0 法线，不造伪法线）。
    """
    groups = {}   # id(基面) -> [基面, 表面, 拼接顶点表]
    for base, pos, quat, size in instances:
        q = glm.normalize(glm.quat(*quat))
        sx, sy, sz = (float(size[0]), float(size[1]), float(size[2]))
        px, py, pz = (float(pos[0]), float(pos[1]), float(pos[2]))
        for face in base.faces:
            slot = groups.get(id(face))
            if slot is None:
                slot = groups[id(face)] = [face, face.surface, []]
            out = slot[2]
            for v in face.vertex:
                p = q * glm.vec3(v[0] * sx, v[1] * sy, v[2] * sz)
                n = q * glm.vec3(v[5], v[6], v[7])
                ln = glm.length(n)
                out.append((p.x + px, p.y + py, p.z + pz, v[3], v[4],
                            n.x / ln if ln > 0.0 else 0.0,
                            n.y / ln if ln > 0.0 else 0.0,
                            n.z / ln if ln > 0.0 else 0.0))
    faces = [soup3D.Face("triangle_b", surf, verts)
             for _, surf, verts in groups.values()]
    return soup3D.Model(0, 0, 0, *faces)
