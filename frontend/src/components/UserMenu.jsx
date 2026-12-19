import { ChevronDown } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Avatar } from './ui';

export default function UserMenu({ user, logout, trigger }) {
  const id = trigger['aria-controls'];
  const open = trigger['aria-expanded'];
  const name = user.public_name;

  return (
    <div className="ca-header-anchor ca-header-account">
      <button
        {...trigger}
        className="ca-header-control ca-header-user"
        type="button"
        aria-label={name + ' account menu'}
        aria-haspopup="dialog"
      >
        <Avatar initials={user.initials} name={name} avatarUrl={user.avatar_url} />
        <span className="ca-header-identity">
          <strong>{name}</strong>
          {user.reg_no && <small>{user.reg_no}</small>}
        </span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      <div id={id} className="ca-header-panel ca-header-menu" role="dialog" aria-label="Account" hidden={!open}>
        <Link to="/profile" className="ca-header-menu-item" data-header-focus>Profile</Link>
        <Link to="/profile/settings" className="ca-header-menu-item">Profile settings</Link>
        <button type="button" className="ca-header-menu-item" onClick={logout}>Sign out</button>
      </div>
    </div>
  );
}
