using System;

namespace UnityEngine
{
    public class Collider : Component
    {
        public bool isTrigger;
        public bool enabled = true;
        public Rigidbody attachedRigidbody;
    }

    public class BoxCollider : Collider
    {
        public Vector3 center;
        public Vector3 size = Vector3.one;
    }

    public class SphereCollider : Collider
    {
        public float radius = 0.5f;
        public Vector3 center;
    }

    public class MeshCollider : Collider
    {
        public Mesh sharedMesh;
        public bool convex;
    }

    public class Rigidbody : Component
    {
        public bool isKinematic;
        public bool useGravity = true;
        public Vector3 velocity;
        public CollisionDetectionMode collisionDetectionMode;
    }

    public enum CollisionDetectionMode { Discrete = 0, Continuous = 1 }

    public class Collision
    {
        public Collider collider;
        public GameObject gameObject;
    }
}
