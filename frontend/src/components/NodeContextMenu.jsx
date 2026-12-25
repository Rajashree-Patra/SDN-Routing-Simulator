import { Copy, Eye, Pencil, Trash2 } from "lucide-react";

function NodeContextMenu({ menu, onViewDetails, onRename, onDuplicate, onDelete, onClose }) {
  if (!menu) return null;

  return (
    <div
      className="node-context-menu"
      style={{ top: menu.y, left: menu.x }}
      role="menu"
      aria-label="Device actions"
      onMouseLeave={onClose}
    >
      <div className="context-menu-title">{menu.label}</div>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          onViewDetails(menu.nodeId);
          onClose();
        }}
      >
        <Eye size={14} />
        <span>View Details</span>
      </button>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          onRename(menu.nodeId);
          onClose();
        }}
      >
        <Pencil size={14} />
        <span>Rename Device</span>
      </button>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          onDuplicate(menu.nodeId);
          onClose();
        }}
      >
        <Copy size={14} />
        <span>Duplicate Device</span>
      </button>
      <div className="context-menu-divider" />
      <button
        type="button"
        role="menuitem"
        className="context-menu-danger"
        onClick={() => {
          onDelete(menu.nodeId);
          onClose();
        }}
      >
        <Trash2 size={14} />
        <span>Delete Device</span>
      </button>
    </div>
  );
}

export default NodeContextMenu;
