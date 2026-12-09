"""Review cuboids from original Fuel Truck shells, without splitting its mesh."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from phase2b_raster import transform_points


def fuel_component_bounds(asset):
    groups = {"tractor": [], "trailer": []}
    ambiguous = 0
    for part in asset.parts:
        node = part["name"].split("/")[-2]
        vertices,inverse = np.unique(np.round(part["v"],4),axis=0,return_inverse=True)
        triangles = inverse[part["f"]]
        _,shell = connected_components(coo_matrix(
            (np.ones(triangles.size),(triangles.ravel(),triangles[:,[1,2,0]].ravel())),
            shape=(len(vertices),len(vertices))),directed=False)
        for component in np.unique(shell):
            points = vertices[shell==component]
            lo,hi = points.min(0),points.max(0)
            if node=="Circle.003":
                group = "trailer"
            elif node=="Cube.071":
                group = "tractor"
            elif node=="Circle.010":
                # Tank shell runs over the fifth wheel; never cut it at the hitch.
                group = "tractor" if lo[0]>4.8 else "trailer"
            elif hi[0]<-.5:
                group = "trailer"
            elif lo[0]>1.8:
                group = "tractor"
            else:
                ambiguous += int((shell[triangles[:,0]]==component).sum())
                continue
            groups[group].append(points)
    bounds = {k:(np.vstack(v).min(0),np.vstack(v).max(0)) for k,v in groups.items()}
    return bounds,ambiguous


def fuel_component_annotations(bounds,pose):
    out = []
    for component,(lo,hi) in bounds.items():
        center = transform_points(((lo+hi)/2)[None],pose["transform"])[0]
        out.append(dict(component=component,parent_object_id=pose["object_id"],center_lidar_m=center.tolist(),
                        dimensions_m=(hi-lo).tolist(),yaw_rad=pose["box"]["yaw"],
                        purpose="REVIEW_COMPONENT_CUBOID",training_label=None))
    return out
