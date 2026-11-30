"""快照式撤销栈（3.2 赛道编辑器）：深拷贝 before/after，容量 100。

行为等价 spec 的命令模式：每次操作一个撤销单元（label 供 UI 显示）；
落地为 memento 快照——编辑器状态是纯数据（project_store dataclass），
deepcopy 成本可忽略，且免除七类命令类的样板与漏改风险。"""
import copy


def project_state(p) -> tuple:
    """工程可变状态快照（名称/场景/takeoff/各列表深拷贝）"""
    return (p.name, p.scene, tuple(p.takeoff), p.start_is_end,
            copy.deepcopy(p.generators), copy.deepcopy(p.models),
            copy.deepcopy(p.checkpoints), copy.deepcopy(p.references))


def apply_state(p, state) -> None:
    """就地恢复快照（保持 Project 实例引用不变，UI 引用不断）"""
    (p.name, p.scene, p.takeoff, p.start_is_end,
     p.generators, p.models, p.checkpoints, p.references) = (
        state[0], state[1], tuple(state[2]), state[3],
        state[4], state[5], state[6], state[7])


class UndoStack:
    def __init__(self, capacity: int = 100):
        self.capacity = capacity
        self._undo = []    # [(label, before, after)]
        self._redo = []

    def push(self, label: str, before, after) -> None:
        """外部已持有 before/after 快照的入口（如手柄拖拽中途实时改、
        松手才入栈）；相等（无实际变化）不入栈"""
        if before == after:
            return
        self._undo.append((label, before, after))
        self._redo.clear()
        del self._undo[:-self.capacity]

    def commit(self, p, label: str, mutate) -> None:
        """快照 → 执行 mutate → 入栈（常规入口）"""
        before = project_state(p)
        mutate()
        self.push(label, before, project_state(p))

    def undo(self, p) -> "str | None":
        if not self._undo:
            return None
        label, before, after = self._undo.pop()
        apply_state(p, before)
        self._redo.append((label, before, after))
        return label

    def redo(self, p) -> "str | None":
        if not self._redo:
            return None
        label, before, after = self._redo.pop()
        apply_state(p, after)
        self._undo.append((label, before, after))
        return label

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)
