import { DeleteOutlined, InfoCircleOutlined, PictureOutlined } from '@ant-design/icons';
import { Button, Checkbox, Tag } from 'antd';
import { AuthImage } from '../../components/AuthImage';
import styles from './ImageLibraryMeta.module.css';
import type { GalleryImage } from './imageLibraryMappers';

const MAX_VISIBLE_TAGS = 3;

export function ImageLibraryCard({
  image,
  selectable,
  selected,
  showDelete,
  onToggleSelect,
  onOpenDetail,
  onDelete,
}: {
  image: GalleryImage;
  selectable: boolean;
  selected: boolean;
  showDelete: boolean;
  onToggleSelect: () => void;
  onOpenDetail: () => void;
  onDelete: () => void;
}) {
  const hiddenTags = image.tags.length - MAX_VISIBLE_TAGS;
  return (
    <div className={`img-lib-item ${styles.card}`}>
      <div className="img-lib-thumb">
        {image.url ? (
          <AuthImage src={image.url} alt={image.name} preview />
        ) : (
          <div className="img-lib-thumb-placeholder">
            <PictureOutlined />
          </div>
        )}
        {selectable ? (
          <Checkbox
            className={styles.thumbSelect}
            checked={selected}
            onChange={onToggleSelect}
            aria-label={`选择 ${image.name}`}
          />
        ) : null}
        {showDelete ? (
          <button type="button" className="img-lib-item-del" onClick={onDelete} aria-label="删除">
            <DeleteOutlined />
          </button>
        ) : null}
      </div>
      <div className={styles.cardName}>
        <span className={styles.cardNameText} title={image.name}>
          {image.name}
        </span>
        <Button
          type="text"
          size="small"
          icon={<InfoCircleOutlined />}
          onClick={onOpenDetail}
          aria-label="图片详情"
        />
      </div>
      <div className={styles.cardTags}>
        {image.category ? <Tag color="blue">{image.category}</Tag> : null}
        {image.tags.slice(0, MAX_VISIBLE_TAGS).map((tag) => (
          <Tag key={tag}>{tag}</Tag>
        ))}
        {hiddenTags > 0 ? <Tag>+{hiddenTags}</Tag> : null}
      </div>
      <div className={styles.cardMeta}>
        <span>
          {image.size} · {image.createdAt.slice(0, 10)}
        </span>
        <span className={styles.usage}>{image.usageCount > 0 ? `引用 ${image.usageCount}` : '未使用'}</span>
      </div>
    </div>
  );
}
