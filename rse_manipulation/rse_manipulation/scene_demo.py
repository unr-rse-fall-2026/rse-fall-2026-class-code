#!/usr/bin/env python3
"""[D][1] class demo: what MoveIt knows about the world.

Same node as move_group_demo, with three new kinds of step:

    ('preview', 'arm', (dx, dy, dz))  plan an offset move, but don't execute it;
                                      report whether it planned and keep going
    ('scene', 'add' | 'remove', id)   put a world object in, or take it out
    ('scene', 'attach' | 'detach', id)  hold an object, or let it go

The sequence shows two things:
  1. The same goal, into the table, plans with an empty scene and fails once
     the table is in the scene. Same error text as an unreachable goal, but
     now because every goal state is in collision.
  2. An attached object rides along with the gripper (watch RViz) and counts
     as part of the robot while it is held.

Run (three terminals):
    ros2 launch rse_gazebo warehouse_manipulator.launch.py
    ros2 launch rse_moveit_config move_group.launch.py
    ros2 run rse_manipulation scene_demo

Scene changes live in move_group, not in this node: they stay after the node
exits. The sequence starts and ends by removing what it adds.
"""

import rclpy
from moveit_msgs.msg import MoveItErrorCodes
from moveit_msgs.srv import ApplyPlanningScene
from tf2_ros import TransformException

from rse_manipulation.move_group_demo import PLANNING_FRAME, TIP_LINK, MoveGroupDemo
from rse_manipulation.moveit_goals import error_code_name, make_move_group_goal
from rse_manipulation.planning_scene import (
    add_objects,
    attach_object,
    box_object,
    detach_object,
    remove_object,
)

# The pick table, as a box from the floor to the table top, in base_link.
# Same numbers as A5's config/scene.yaml: the robot is parked facing the table.
TABLE = box_object('pick_table', PLANNING_FRAME, (0.65, 0.0, 0.345), (0.60, 1.00, 0.84))

# A 5 cm cube held between the pads, centered on tool_frame.
HELD_CUBE = box_object('held_cube', TIP_LINK, (0.0, 0.0, 0.0), (0.05, 0.05, 0.05))

# Links allowed to touch the held cube: the gripper itself.
GRIPPER_LINKS = ['tool_frame', 'end_effector_link',
                 'right_finger_prox_link', 'left_finger_prox_link']

SCENE_SEQUENCE = [
    # start clean (these may "fail" if nothing is there; that's fine)
    ('scene', 'remove', 'pick_table'),
    ('scene', 'detach', 'held_cube'),
    ('scene', 'remove', 'held_cube'),

    # 1. the same goal, without and with the table
    ('named', 'arm', 'ready'),
    ('preview', 'arm', (0.08, 0.0, -0.30)),   # empty scene: plans into the table
    ('scene', 'add', 'pick_table'),
    ('preview', 'arm', (0.08, 0.0, -0.30)),   # same goal: now in collision
    ('offset', 'arm', (0.08, 0.0, -0.10)),    # hovering over the table is fine

    # 2. holding something
    ('scene', 'attach', 'held_cube'),
    ('named', 'arm', 'ready'),                # the cube rides along in RViz
    ('scene', 'detach', 'held_cube'),         # let go: it stays where it was
    ('scene', 'remove', 'held_cube'),

    # leave move_group's scene the way we found it
    ('scene', 'remove', 'pick_table'),
]


class SceneDemo(MoveGroupDemo):

    def __init__(self):
        super().__init__()
        self.sequence = SCENE_SEQUENCE
        self.scene_client = self.create_client(ApplyPlanningScene, 'apply_planning_scene')

    def start(self):
        # Also wait for move_group's planning-scene service before step 1.
        if not self.scene_client.wait_for_service(timeout_sec=10.0):
            self.start_timer.cancel()
            self.fail('No /apply_planning_scene service. Is move_group.launch.py running?')
            return
        super().start()

    # -------------------------------------------------------- step dispatch
    def send_current_step(self):
        if self.index < len(self.sequence):
            kind, group, target = self.sequence[self.index]
            if kind == 'scene':
                self.apply_scene(group, target)
                return
            if kind == 'preview':
                self.send_preview(target)
                return
        super().send_current_step()   # 'named' and 'offset', as before

    def step_label(self):
        return f'[{self.index + 1}/{len(self.sequence)}] {self.sequence[self.index]}'

    # -------------------------------------------------------- plan, don't move
    def send_preview(self, offset):
        try:
            constraints = self.build_constraints('offset', 'arm', offset)
        except TransformException as err:
            self.fail(f'Could not build goal for {self.sequence[self.index]}: {err!r}')
            return
        goal = make_move_group_goal('arm', constraints, PLANNING_FRAME, plan_only=True)
        self.get_logger().info(f'{self.step_label()}  (plan only)')
        self.last_feedback = ''
        future = self.client.send_goal_async(goal, feedback_callback=self.on_feedback)
        future.add_done_callback(self.on_goal_response)

    def on_result(self, future):
        if self.sequence[self.index][0] != 'preview':
            super().on_result(future)   # a real move: stop on failure, as before
            return
        # A preview reports either way and moves on: failing is the point.
        code = future.result().result.error_code.val
        if code == MoveItErrorCodes.SUCCESS:
            self.get_logger().info('    planned (not executed): see the path in RViz')
        else:
            self.get_logger().warn(f'    could not plan: {error_code_name(code)}')
        self.index += 1
        self.send_current_step()

    # ---------------------------------------------------- planning scene steps
    def apply_scene(self, action, object_id):
        if action == 'add':
            diff = add_objects([TABLE])
        elif action == 'remove':
            diff = remove_object(object_id)
        elif action == 'attach':
            diff = attach_object(HELD_CUBE, TIP_LINK, GRIPPER_LINKS)
        elif action == 'detach':
            diff = detach_object(object_id, TIP_LINK)
        else:
            self.fail(f'unknown scene action {action!r}')
            return
        if not self.scene_client.service_is_ready():
            self.fail('No /apply_planning_scene service. Is move_group running?')
            return
        self.get_logger().info(self.step_label())
        future = self.scene_client.call_async(ApplyPlanningScene.Request(scene=diff))
        future.add_done_callback(self.on_scene_applied)

    def on_scene_applied(self, future):
        action = self.sequence[self.index][1]
        ok = future.result() is not None and future.result().success
        if ok:
            self.get_logger().info('    planning scene updated')
        elif action in ('remove', 'detach'):
            # Removing something that isn't there is reported as a failure.
            self.get_logger().info('    nothing to remove')
        else:
            self.fail(f'move_group did not apply {self.sequence[self.index]}')
            return
        self.index += 1
        self.send_current_step()


def main(args=None):
    rclpy.init(args=args)
    node = SceneDemo()
    while rclpy.ok() and not node.finished():
        rclpy.spin_once(node, timeout_sec=0.1)
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
