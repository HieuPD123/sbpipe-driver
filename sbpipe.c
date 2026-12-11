// SPDX-License-Identifier: GPL-2.0
#include <linux/atomic.h>
#include <linux/cdev.h>
#include <linux/device.h>
#include <linux/fs.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#define DEVICE_NAME "sbpipe"
#define DEVICE_COUNT 2
#define ATOMIC_WRITE_SIZE 64

struct sbpipe_device {
	struct cdev cdev;
	dev_t devt;
	u8 *ring;
	u8 *scratch;
	size_t head;
	size_t tail;
	size_t used;
	unsigned int writers;
	struct mutex lock;
	wait_queue_head_t readers_wait;
	wait_queue_head_t writers_wait;
	atomic64_t read_generation;
	atomic64_t write_generation;
};

static unsigned int capacity = 4096;
module_param(capacity, uint, 0444);
MODULE_PARM_DESC(capacity, "Ring capacity in bytes per device (minimum 64)");

static struct sbpipe_device devices[DEVICE_COUNT];
static struct class *sbpipe_class;
static dev_t first_devt;
static bool ready;

static size_t ring_advance(size_t pos, size_t count)
{
	size_t to_end = capacity - pos;

	return count < to_end ? pos + count : count - to_end;
}

static void ring_peek(struct sbpipe_device *dev, size_t count)
{
	size_t first = min_t(size_t, count, capacity - dev->head);

	memcpy(dev->scratch, dev->ring + dev->head, first);
	memcpy(dev->scratch + first, dev->ring, count - first);
}

static void ring_append(struct sbpipe_device *dev, size_t count)
{
	size_t first = min_t(size_t, count, capacity - dev->tail);

	memcpy(dev->ring + dev->tail, dev->scratch, first);
	memcpy(dev->ring, dev->scratch + first, count - first);
	dev->tail = ring_advance(dev->tail, count);
	dev->used += count;
}

static int sbpipe_open(struct inode *inode, struct file *file)
{
	struct sbpipe_device *dev;
	int ret;

	if (!smp_load_acquire(&ready))
		return -ENODEV;
	dev = container_of(inode->i_cdev, struct sbpipe_device, cdev);
	ret = stream_open(inode, file);
	if (ret)
		return ret;
	file->private_data = dev;
	if (file->f_mode & FMODE_WRITE) {
		mutex_lock(&dev->lock);
		dev->writers++;
		mutex_unlock(&dev->lock);
	}
	return 0;
}

static int sbpipe_release(struct inode *inode, struct file *file)
{
	struct sbpipe_device *dev = file->private_data;
	bool last_writer;

	if (!(file->f_mode & FMODE_WRITE))
		return 0;
	mutex_lock(&dev->lock);
	last_writer = --dev->writers == 0;
	if (last_writer)
		atomic64_inc(&dev->read_generation);
	mutex_unlock(&dev->lock);
	if (last_writer)
		wake_up_interruptible(&dev->readers_wait);
	return 0;
}

static ssize_t sbpipe_read(struct file *file, char __user *buf, size_t count,
			   loff_t *ppos)
{
	struct sbpipe_device *dev = file->private_data;
	s64 generation;
	size_t copied;
	int ret;

	if (!count)
		return 0;
	for (;;) {
		if (mutex_lock_interruptible(&dev->lock))
			return -ERESTARTSYS;
		if (dev->used)
			break;
		if (!dev->writers || (file->f_flags & O_NONBLOCK)) {
			ret = dev->writers ? -EAGAIN : 0;
			mutex_unlock(&dev->lock);
			return ret;
		}
		/* A change before wait registration is visible in the predicate. */
		generation = atomic64_read(&dev->read_generation);
#ifndef SBPIPE_TEST_HOLD_MUTEX
		mutex_unlock(&dev->lock);
#endif
		ret = wait_event_interruptible(dev->readers_wait,
			atomic64_read(&dev->read_generation) != generation);
#ifdef SBPIPE_TEST_HOLD_MUTEX
		/* Only the test module waits with the lock held. A signal ends it. */
		mutex_unlock(&dev->lock);
#endif
		if (ret)
			return ret;
	}

	copied = min(count, dev->used);
	ring_peek(dev, copied);
	if (copy_to_user(buf, dev->scratch, copied)) {
		mutex_unlock(&dev->lock);
		return -EFAULT;
	}
	dev->head = ring_advance(dev->head, copied);
	dev->used -= copied;
	atomic64_inc(&dev->write_generation);
	mutex_unlock(&dev->lock);
	wake_up_interruptible(&dev->writers_wait);
	return copied;
}

static ssize_t sbpipe_write(struct file *file, const char __user *buf,
			    size_t count, loff_t *ppos)
{
	struct sbpipe_device *dev = file->private_data;
	size_t needed = count <= ATOMIC_WRITE_SIZE ? count : 1;
	s64 generation;
	size_t copied;
	int ret;

	if (!count)
		return 0;
	for (;;) {
		if (mutex_lock_interruptible(&dev->lock))
			return -ERESTARTSYS;
		if (capacity - dev->used >= needed)
			break;
		if (file->f_flags & O_NONBLOCK) {
			mutex_unlock(&dev->lock);
			return -EAGAIN;
		}
		generation = atomic64_read(&dev->write_generation);
		mutex_unlock(&dev->lock);
		ret = wait_event_interruptible(dev->writers_wait,
			atomic64_read(&dev->write_generation) != generation);
		if (ret)
			return ret;
	}

	copied = min(count, capacity - dev->used);
	if (copy_from_user(dev->scratch, buf, copied)) {
		mutex_unlock(&dev->lock);
		return -EFAULT;
	}
	ring_append(dev, copied);
	atomic64_inc(&dev->read_generation);
	mutex_unlock(&dev->lock);
	wake_up_interruptible(&dev->readers_wait);
	return copied;
}

static __poll_t sbpipe_poll(struct file *file, poll_table *wait)
{
	struct sbpipe_device *dev = file->private_data;
	__poll_t events = 0;

	poll_wait(file, &dev->readers_wait, wait);
	poll_wait(file, &dev->writers_wait, wait);
	mutex_lock(&dev->lock);
	if (dev->used)
		events |= EPOLLIN | EPOLLRDNORM;
	if (dev->used < capacity)
		events |= EPOLLOUT | EPOLLWRNORM;
	mutex_unlock(&dev->lock);
	return events;
}

static const struct file_operations sbpipe_fops = {
	.owner = THIS_MODULE,
	.open = sbpipe_open,
	.release = sbpipe_release,
	.read = sbpipe_read,
	.write = sbpipe_write,
	.poll = sbpipe_poll,
};

static int sbpipe_add_device(struct sbpipe_device *dev, unsigned int index)
{
	struct device *node;
	int ret = -ENOMEM;

	dev->devt = MKDEV(MAJOR(first_devt), MINOR(first_devt) + index);
	dev->ring = kvmalloc(capacity, GFP_KERNEL);
	if (!dev->ring)
		return ret;
	dev->scratch = kvmalloc(capacity, GFP_KERNEL);
	if (!dev->scratch)
		goto free_ring;

	mutex_init(&dev->lock);
	init_waitqueue_head(&dev->readers_wait);
	init_waitqueue_head(&dev->writers_wait);
	atomic64_set(&dev->read_generation, 0);
	atomic64_set(&dev->write_generation, 0);
	cdev_init(&dev->cdev, &sbpipe_fops);
	dev->cdev.owner = THIS_MODULE;
	ret = cdev_add(&dev->cdev, dev->devt, 1);
	if (ret)
		goto free_scratch;
	node = device_create(sbpipe_class, NULL, dev->devt, NULL, DEVICE_NAME "%u", index);
	if (!IS_ERR(node))
		return 0;
	ret = PTR_ERR(node);
	cdev_del(&dev->cdev);
free_scratch:
	kvfree(dev->scratch);
free_ring:
	kvfree(dev->ring);
	return ret;
}

static void sbpipe_remove_device(struct sbpipe_device *dev)
{
	device_destroy(sbpipe_class, dev->devt);
	cdev_del(&dev->cdev);
	kvfree(dev->scratch);
	kvfree(dev->ring);
}

static int __init sbpipe_init(void)
{
	unsigned int i;
	int ret;

	if (capacity < ATOMIC_WRITE_SIZE)
		return -EINVAL;
	ret = alloc_chrdev_region(&first_devt, 0, DEVICE_COUNT, DEVICE_NAME);
	if (ret)
		return ret;
	sbpipe_class = class_create(DEVICE_NAME);
	if (IS_ERR(sbpipe_class)) {
		ret = PTR_ERR(sbpipe_class);
		goto release_region;
	}
	for (i = 0; i < DEVICE_COUNT; ++i) {
		ret = sbpipe_add_device(&devices[i], i);
		if (ret)
			goto remove_devices;
	}
	smp_store_release(&ready, true);
	pr_info("sbpipe: registered major=%u capacity=%u\n", MAJOR(first_devt), capacity);
	return 0;

remove_devices:
	while (i)
		sbpipe_remove_device(&devices[--i]);
	class_destroy(sbpipe_class);
release_region:
	unregister_chrdev_region(first_devt, DEVICE_COUNT);
	return ret;
}

static void __exit sbpipe_exit(void)
{
	unsigned int i = DEVICE_COUNT;

	while (i)
		sbpipe_remove_device(&devices[--i]);
	class_destroy(sbpipe_class);
	unregister_chrdev_region(first_devt, DEVICE_COUNT);
	pr_info("sbpipe: unregistered\n");
}

module_init(sbpipe_init);
module_exit(sbpipe_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Two independent bounded FIFO character streams");
