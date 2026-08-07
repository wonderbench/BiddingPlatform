import defaultAvatar from '../assets/avatar.jpg';
import { uploadAvatar } from '../api/client';
import { useAuth } from '../contexts/AuthContext';

export function resolveAvatarSrc(avatarUrl: string | null | undefined): string {
  if (!avatarUrl) return defaultAvatar;
  if (avatarUrl.startsWith('http') || avatarUrl.startsWith('data:')) return avatarUrl;
  return avatarUrl.startsWith('/') ? avatarUrl : `/${avatarUrl}`;
}

export function useUserAvatar() {
  const { user, refreshMe } = useAuth();
  const avatarUrl = resolveAvatarSrc(user?.avatar_url);

  const updateAvatarFromFile = async (file: File) => {
    const updated = await uploadAvatar(file);
    await refreshMe();
    return resolveAvatarSrc(updated.avatar_url);
  };

  return { avatarUrl, updateAvatarFromFile };
}

export { defaultAvatar };
