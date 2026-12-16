"""Sprite renderer — port of ``src/FxePet/UI/PetCanvas.cs`` drawing rules."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRegion

from .controller import PetState


def resolve_frame(snapshot, clips):
    if snapshot.active_clip_id is not None:
        clip = clips.get_clip(snapshot.active_clip_id)
        if clip is not None and clip.frames:
            return clip.frames[min(snapshot.frame_index, len(clip.frames) - 1)]
    frames = clips.get_crawl_frames()
    if frames:
        return frames[snapshot.frame_index % len(frames)]
    return None


def draw_pet(painter: QPainter, snapshot, clips, anchor_local_x: float, anchor_local_y: float,
             canvas_width: float, canvas_height: float) -> None:
    if not snapshot.visible:
        return
    frame = resolve_frame(snapshot, clips)
    if frame is None:
        return

    w = snapshot.render_width
    h = snapshot.render_height

    painter.save()

    # Exclude the solid window corner quadrant when rounding a protruding convex corner.
    cm = snapshot.corner_mask
    if cm is not None and snapshot.active_clip_id is None:
        vx = anchor_local_x + (cm.vertex_x - snapshot.anchor_x)
        vy = anchor_local_y + (cm.vertex_y - snapshot.anchor_y)
        rx0 = 0.0 if cm.solid_dir_x < 0 else vx
        rx1 = vx if cm.solid_dir_x < 0 else canvas_width
        ry0 = 0.0 if cm.solid_dir_y < 0 else vy
        ry1 = vy if cm.solid_dir_y < 0 else canvas_height
        if rx1 > rx0 + 0.5 and ry1 > ry0 + 0.5:
            full = QRegion(0, 0, int(math.ceil(canvas_width)), int(math.ceil(canvas_height)))
            solid = QRegion(int(rx0), int(ry0), int(math.ceil(rx1 - rx0)), int(math.ceil(ry1 - ry0)))
            painter.setClipRegion(full.subtracted(solid))

    painter.translate(anchor_local_x, anchor_local_y)

    if snapshot.state == PetState.FALLING:
        painter.translate(0, -h * 0.5)
        painter.rotate(snapshot.rotation_deg)
        painter.translate(0, h * 0.5)
    else:
        painter.rotate(snapshot.rotation_deg)

    sx = (-1.0 if snapshot.flip_horizontal else 1.0) * snapshot.squash_x
    sy = snapshot.squash_y
    painter.scale(sx, sy)

    crop_ratio = min(0.60, max(0.0, snapshot.bottom_crop_ratio))
    is_edge_seated = snapshot.state not in (PetState.FALLING, PetState.DRAGGING)
    seat = 1.0 if is_edge_seated else 0.0

    if snapshot.active_clip_id is None and snapshot.state == PetState.CRAWLING:
        effective_crop = max(crop_ratio, 0.01)
        vis_h = max(1.0, h * (1.0 - effective_crop))
        top_y = -vis_h + seat
        draw_rect = QRectF(-w * 0.5, top_y, w, h)
        painter.save()
        painter.setClipRect(QRectF(-w * 0.5, top_y, w, vis_h))
        _draw_with_brightness(painter, frame, draw_rect, snapshot.brightness)
        painter.restore()
    elif snapshot.active_clip_id is not None and snapshot.state == PetState.MUSIC_DANCING:
        trim_h = max(2.0, h * 0.018)
        vis_h = max(1.0, h - trim_h)
        top_y = -vis_h + seat
        draw_rect = QRectF(-w * 0.5, top_y, w, h)
        painter.save()
        painter.setClipRect(QRectF(-w * 0.5, top_y, w, vis_h))
        _draw_with_brightness(painter, frame, draw_rect, snapshot.brightness)
        painter.restore()
    else:
        draw_rect = QRectF(-w * 0.5, -h + seat, w, h)
        _draw_with_brightness(painter, frame, draw_rect, snapshot.brightness)

    painter.restore()

    if snapshot.dizzy_intensity > 0.01:
        _draw_dizzy_stars(painter, anchor_local_x, anchor_local_y - h * 1.12, w, h,
                          snapshot.dizzy_phase_rad, snapshot.dizzy_intensity)


def _draw_with_brightness(painter: QPainter, frame: QImage, rect: QRectF, brightness: float) -> None:
    painter.drawImage(rect, frame)
    if abs(brightness - 1.0) <= 0.005:
        return
    painter.save()
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
    if brightness < 1.0:
        alpha = min(0.75, max(0.0, 1.0 - brightness))
        painter.fillRect(rect, QColor(0, 0, 0, int(alpha * 255)))
    else:
        alpha = min(0.45, max(0.0, (brightness - 1.0) * 0.65))
        painter.fillRect(rect, QColor(255, 255, 255, int(alpha * 255)))
    painter.restore()


def _draw_dizzy_stars(painter: QPainter, cx: float, cy: float, pet_w: float, pet_h: float,
                      phase_rad: float, opacity: float) -> None:
    painter.save()
    painter.setOpacity(opacity)

    rx = pet_w * 0.38
    ry = pet_h * 0.13
    orbit_pen = QPen(QColor(150, 255, 232, 130), 1.4)
    orbit_pen.setStyle(Qt.PenStyle.DashLine)
    painter.setPen(orbit_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(cx, cy), rx, ry)

    ink = QPen(QColor(26, 18, 22), 1.6)
    ink.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    for i in range(3):
        angle = phase_rad + i * (math.pi * 2.0 / 3)
        sx = cx + math.cos(angle) * rx
        sy = cy + math.sin(angle) * ry
        depth_scale = 0.80 + 0.30 * ((math.sin(angle) + 1.0) * 0.5)
        outer_r = max(3.0, pet_h * 0.11) * depth_scale
        inner_r = outer_r * 0.42
        path = QPainterPath()
        spin = angle * 0.7
        for k in range(8):
            r = outer_r if k % 2 == 0 else inner_r
            a = spin + k * math.pi / 4.0
            pt = QPointF(sx + math.cos(a) * r, sy + math.sin(a) * r)
            if k == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        painter.setPen(ink)
        painter.setBrush(QColor(255, 224, 92) if i % 2 == 0 else QColor(255, 168, 196))
        painter.drawPath(path)

    painter.restore()
