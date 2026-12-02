"""Helpers for changing MoveIt's planning scene.

MoveIt only avoids what is in its planning scene. It can't see Gazebo, so the
table and the cube are invisible to it until we add matching objects.

The planning scene holds:
  * the robot's current state (from /joint_states)
  * world collision objects: obstacles, like the table
  * attached collision objects: things the robot is holding, which move
    with a link and count as part of the robot

Each function returns a moveit_msgs/msg/PlanningScene *diff*: only the change.
Send it to move_group with the moveit_msgs/srv/ApplyPlanningScene service at
/apply_planning_scene, and check response.success.

box_object(), add_objects() and remove_object() match the ones A5 provides.
"""

from geometry_msgs.msg import Pose
from moveit_msgs.msg import AttachedCollisionObject, CollisionObject, PlanningScene
from shape_msgs.msg import SolidPrimitive


def box_object(object_id, frame_id, center_xyz, size_xyz):
    """An axis-aligned box in frame_id, centered at center_xyz."""
    obj = CollisionObject()
    obj.header.frame_id = frame_id
    obj.id = object_id
    obj.pose.position.x, obj.pose.position.y, obj.pose.position.z = map(float, center_xyz)
    obj.pose.orientation.w = 1.0
    obj.primitives.append(SolidPrimitive(type=SolidPrimitive.BOX,
                                         dimensions=[float(s) for s in size_xyz]))
    local = Pose()
    local.orientation.w = 1.0
    obj.primitive_poses.append(local)
    obj.operation = CollisionObject.ADD
    return obj


def _diff():
    scene = PlanningScene()
    scene.is_diff = True
    scene.robot_state.is_diff = True
    return scene


def add_objects(objects):
    """Add (or replace) world collision objects."""
    scene = _diff()
    scene.world.collision_objects = list(objects)
    return scene


def remove_object(object_id):
    """Remove a world collision object."""
    obj = CollisionObject(id=object_id, operation=CollisionObject.REMOVE)
    scene = _diff()
    scene.world.collision_objects = [obj]
    return scene


def attach_object(obj, link, touch_links):
    """Attach obj to a robot link: from now on it moves with that link.

    obj's pose is relative to its header.frame_id; use the link itself as
    the frame to place it relative to the gripper. touch_links are links
    allowed to touch the object (the gripper pads), so holding it doesn't
    count as a collision.
    """
    attached = AttachedCollisionObject(link_name=link, object=obj,
                                       touch_links=list(touch_links))
    scene = _diff()
    scene.robot_state.attached_collision_objects = [attached]
    return scene


def detach_object(object_id, link):
    """Detach an object. MoveIt leaves it in the world where it was let go."""
    attached = AttachedCollisionObject(link_name=link)
    attached.object.id = object_id
    attached.object.operation = CollisionObject.REMOVE
    scene = _diff()
    scene.robot_state.attached_collision_objects = [attached]
    return scene
