"""Direction contracts for field trunks, separate from terminal/MCU feeders."""
from dataclasses import dataclass

@dataclass(frozen=True)
class FieldPathPolicy:
    role: str
    angle: float = 0

    def __post_init__(self):
        if self.role not in ('row','column'):
            raise ValueError('Field role must be row or column')

    def accepts_path(self,points):
        for a,b in zip(points,points[1:]):
            dx,dy=b[0]-a[0],b[1]-a[1]
            if not dx and not dy:continue
            if self.angle:
                from smilepcb.key_pose import turn
                from .cluster_axes import ROUNDING_NM
                dx,dy=turn(dx,dy,-self.angle)
                if self.role=='row':
                    if abs(dy)>ROUNDING_NM:return False
                elif abs(dy)<=ROUNDING_NM or min(abs(dx),abs(abs(dx)-abs(dy)))>2*ROUNDING_NM:
                    return False
                continue
            if self.role=='row':
                if dy:return False
            elif not dy or dx and abs(dx)!=abs(dy):return False
        return True
