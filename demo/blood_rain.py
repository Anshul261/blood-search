"""Render an original red-lit rain opening with Blender Cycles."""

import argparse
import math
from pathlib import Path
import random
import sys

import bpy
from mathutils import Vector
import numpy as np


def arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preview", action="store_true")
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return parser.parse_args(args)


def point_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def material(name, color, roughness, coat=.6):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["IOR"].default_value = 1.43
    shader.inputs["Coat Weight"].default_value = coat
    shader.inputs["Coat Roughness"].default_value = .12
    return mat


def area(name, location, energy, color, size, target, shape="DISK"):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = energy
    data.color = color
    data.shape = shape
    data.size = size
    light = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(light)
    light.location = location
    point_at(light, target)
    return light


def main():
    args = arguments()
    args.output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    devices = []
    for backend in ("OPTIX", "CUDA"):
        prefs.compute_device_type = backend
        prefs.refresh_devices()
        devices = [device.name for device in prefs.devices if device.type == backend]
        if devices:
            for device in prefs.devices:
                device.use = device.type == backend
            break
    if not devices:
        raise RuntimeError("An OptiX or CUDA GPU is required for this render.")
    print("Render GPU:", devices, flush=True)
    scene.cycles.device = "GPU"
    scene.cycles.samples = 32
    scene.cycles.use_denoising = True
    if hasattr(scene.cycles, "denoising_use_gpu"):
        scene.cycles.denoising_use_gpu = True
    scene.cycles.max_bounces = 5
    scene.cycles.glossy_bounces = 3
    scene.cycles.transmission_bounces = 2
    scene.cycles.sample_clamp_indirect = 3
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.resolution_percentage = 70 if args.preview else 100
    scene.render.fps = 30
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.use_persistent_data = True
    scene.frame_start = 1
    scene.frame_end = 150
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -.35

    world = bpy.data.worlds.new("Near-black studio")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (.025, .001, .002, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = .08
    scene.world = world

    blood = material("Crimson liquid", (.36, .0025, .008), .17, .75)
    pool_mat = material("Reflective blood pool", (.14, .001, .004), .21, .6)
    noise = pool_mat.node_tree.nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value = 6
    noise.inputs["Detail"].default_value = 2
    bump = pool_mat.node_tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = .18
    bump.inputs["Distance"].default_value = .025
    pool_mat.node_tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    pool_mat.node_tree.links.new(bump.outputs["Normal"],
                                pool_mat.node_tree.nodes["Principled BSDF"].inputs["Normal"])

    # A shallow reflective surface, animated with coherent expanding impact waves.
    count = 150
    xs, ys = np.meshgrid(np.linspace(-10, 10, count), np.linspace(-8, 14, count))
    base_x, base_y = xs.ravel(), ys.ravel()
    vertices = [(float(x), float(y), 0) for x, y in zip(base_x, base_y)]
    faces = []
    for y in range(count-1):
        for x in range(count-1):
            i = y*count+x
            faces.append((i, i+1, i+count+1, i+count))
    mesh = bpy.data.meshes.new("Pool surface")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(pool_mat)
    pool = bpy.data.objects.new("Liquid surface", mesh)
    scene.collection.objects.link(pool)
    for polygon in mesh.polygons:
        polygon.use_smooth = True

    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, radius=1)
    template = bpy.context.object
    drop_mesh = template.data
    for vertex in drop_mesh.vertices:
        z = max(0, vertex.co.z)
        vertex.co.x *= 1-.48*z*z
        vertex.co.y *= 1-.48*z*z
        vertex.co.z *= 1+.2*z
    for polygon in drop_mesh.polygons:
        polygon.use_smooth = True
    drop_mesh.materials.append(blood)
    bpy.data.objects.remove(template, do_unlink=True)

    rng = random.Random(48)
    drops = []
    for i in range(320):
        obj = bpy.data.objects.new("Falling crimson %03d" % i, drop_mesh)
        scene.collection.objects.link(obj)
        x = rng.uniform(-4.8, 4.8)
        y = rng.uniform(-2.7, 7.5)
        size = rng.uniform(.025, .066)
        speed = rng.uniform(3.5, 6.0)
        phase = rng.uniform(0, 8)
        obj.scale = (size, size*.94, size*rng.uniform(1.6, 2.7))
        drops.append((obj, x, y, speed, phase))

    splashes = []
    for i, data in enumerate(drops[:35]):
        particles = []
        for j in range(7):
            obj = bpy.data.objects.new("Impact %02d spray %d" % (i, j), drop_mesh)
            scene.collection.objects.link(obj)
            obj.scale = (.018, .018, .031)
            particles.append((obj, j*math.tau/7+rng.uniform(-.2, .2),
                              rng.uniform(.4, .8), rng.uniform(.8, 1.4)))
        splashes.append((data, particles))

    area("Red key", (-3.5, -1, 6.5), 1700, (1, .025, .04), 4, (0, 2, 2))
    area("Ruby rim", (4, 3, 5), 2400, (1, .009, .02), 3, (0, 1, 2.5))
    strip = area("Red overhead strip", (0, 6, 6), 2900, (1, .06, .075), 7,
                 (0, 1, 1), shape="RECTANGLE")
    strip.data.size_y = .8
    area("Soft front reflection", (0, -5, 4), 420, (1, .22, .24), 5, (0, 2, 2))

    camera_data = bpy.data.cameras.new("Camera")
    camera = bpy.data.objects.new("Camera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera_data.lens = 48
    camera_data.dof.use_dof = True
    camera_data.dof.focus_distance = 10.8
    camera_data.dof.aperture_fstop = 4.0

    def update(current_scene):
        time = (current_scene.frame_current-1)/30
        for obj, x, y, speed, phase in drops:
            obj.location = (x+.04*math.sin(time*.9+y), y, .06+(phase-speed*time) % 8)
        z_values = .006*np.sin(base_x*2+time)*np.cos(base_y*1.8-time*.8)
        for (drop, x, y, speed, phase), particles in splashes:
            age = ((speed*time-phase) % 8) / speed
            visible = age < .65
            if visible:
                distance = np.sqrt((base_x-x)**2+(base_y-y)**2)
                z_values += .038*np.exp(-age*4)*np.exp(-((distance-(.07+age*1.5))/.09)**2)
            for obj, angle, outward, upward in particles:
                height = .035+upward*age-2.5*age*age
                obj.hide_render = not visible or height < .025
                obj.location = (x+math.cos(angle)*outward*age,
                                y+math.sin(angle)*outward*age, max(.02, height))
        coords = np.column_stack((base_x, base_y, z_values)).astype(np.float32)
        mesh.vertices.foreach_set("co", coords.ravel())
        mesh.update()
        noise.inputs["W"].default_value = time*.2
        camera.location = (0, -9.2+time*.045, 4.2)
        point_at(camera, (0, 1.8, 1.8))

    bpy.app.handlers.frame_change_pre.append(update)
    scene.frame_set(50 if args.preview else 1)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output / "blood-rain.blend"))
    if args.preview:
        scene.render.filepath = str(args.output / "preview.png")
        bpy.ops.render.render(write_still=True)
    else:
        scene.render.filepath = str(args.output / "frame-")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
